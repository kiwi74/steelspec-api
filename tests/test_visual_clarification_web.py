"""M1.56H10 — local visual clarification UI tests.

These exercise the real server-rendered pages and the local share links with
TestClient. They check that the page carries the actual crop, the exact source
address, one-click answers, the authority boundary, and the access controls.
"""
from __future__ import annotations

import datetime
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

from app.visual_clarification.domain import (
    PROJECT_SARSFIELD,
    ROLE_FABRICATOR,
    STATUS_REVIEW_REQUIRED,
)
from app.visual_clarification.evidence import EvidencePack
from app.visual_clarification.service import ClarificationService
from app.visual_clarification.store import Store
from app.visual_clarification.web import create_app

UTC = datetime.timezone.utc


class Clock:
    def __init__(self) -> None:
        self.now = datetime.datetime(2026, 11, 4, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime.datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now = self.now + datetime.timedelta(**kwargs)


@pytest.fixture(scope="module")
def pack() -> EvidencePack:
    return EvidencePack.load()


@pytest.fixture()
def clock() -> Clock:
    return Clock()


@pytest.fixture()
def service(pack, tmp_path, clock) -> ClarificationService:
    store = Store(PROJECT_SARSFIELD, tmp_path / "store")
    return ClarificationService(store, pack, clock=clock)


@pytest.fixture()
def client(service) -> TestClient:
    return TestClient(create_app(service))


def _share_links(html: str) -> list[str]:
    return sorted(set(re.findall(r'href="(/share/[^"]+)"', html)))


# ======================================================================================
# Dashboard and question page
# ======================================================================================
def test_dashboard_is_visual_first_and_shows_the_real_evidence(client):
    response = client.get("/")
    assert response.status_code == 200
    body = response.text
    assert "60 Sarsfield Street, Herne Bay" in body
    assert "Released for fabrication" in body
    assert "B6 — same physical member, or separate members?" in body
    assert "/evidence/CLR-0001/B6-S101-PLAN.png" in body
    assert "/evidence/CLR-0001/B6-S102-PLAN.png" in body
    assert "S101 rev F · page 4" in body
    assert "S102 rev F · page 5" in body
    assert "Printed evidence" in body
    assert "NOT_AN_APPROVAL" not in body  # no decision yet
    assert "This is a fabricator&#x27;s physical interpretation" in body
    assert "<script" not in body.lower()
    assert 'href="http' not in body and 'src="http' not in body


def test_question_page_has_one_question_and_all_options(client):
    body = client.get("/review/CLR-0001").text
    assert "Same continuous member" in body
    assert "Separate members" in body
    assert "Not sure — route to engineer" in body
    assert "One click records the answer" in body
    assert "What SteelSpec already knows" in body
    assert "What is needed" in body
    assert "Why it matters" in body
    for evidence_id in ("B6-S101-PLAN", "B6-S102-PLAN", "B6-S101-SECTION",
                        "B6-S102-SECTION"):
        assert f"/evidence/CLR-0001/{evidence_id}.png" in body


def test_one_click_answer_records_and_shows_the_model_delta(client, service):
    response = client.post("/review/CLR-0001/respond",
                           data={"option_id": "SEPARATE-MEMBERS",
                                 "free_text": "Separate members."},
                           follow_redirects=False)
    assert response.status_code == 303
    receipt = client.get(response.headers["location"])
    assert receipt.status_code == 200
    body = receipt.text
    assert "Response recorded" in body
    assert "FABRICATOR_INTERPRETATION" in body
    assert "NOT_AN_APPROVAL" in body
    assert "SEPARATE_MEMBERS" in body
    assert "BEFORE" in body and "AFTER" in body
    assert "not an engineering approval" in body
    assert "Decision DEC-0001" in body
    health = client.get("/health").json()
    assert health["accepted"] == 1
    assert health["fabrication_released"] == 0
    assert health["approval_granted"] is False
    service.assert_no_release()


def test_composer_is_idempotent_and_allows_draft_editing(client):
    first = client.get("/compose").text
    for number in range(1, 6):
        assert f"CLR-000{number}" in first
    assert "CLR-0006" not in first
    response = client.post("/compose", follow_redirects=False)
    assert response.status_code == 303
    second = client.get("/compose").text
    for number in range(1, 6):
        assert f"CLR-000{number}" in second
    assert "CLR-0006" not in second
    edited = client.post(
        "/clarifications/CLR-0001/edit",
        data={"question": "Is B6 one physical member or two?",
              "why": "A repeated mark is not identity."},
        follow_redirects=False)
    assert edited.status_code == 303
    assert "Is B6 one physical member or two?" in client.get("/compose").text


def test_history_links_a_decision_back_to_its_evidence(client):
    response = client.post("/review/CLR-0001/respond",
                           data={"option_id": "SEPARATE-MEMBERS"},
                           follow_redirects=False)
    decision_id = response.headers["location"].rsplit("/", 1)[-1]
    history = client.get("/clarifications/CLR-0001").text
    assert decision_id in history
    assert "B6-S101-PLAN" in history
    assert "S101 rev F" in history
    assert "NOT_AN_APPROVAL" in history
    index = client.get("/history").text
    assert decision_id in index


# ======================================================================================
# Share link
# ======================================================================================
def test_share_link_renders_one_question_without_owner_navigation(client):
    sent = client.post("/clarifications/CLR-0004/send")
    links = _share_links(sent.text)
    assert len(links) == 1
    share = client.get(links[0])
    assert share.status_code == 200
    body = share.text
    assert "ST2" in body
    assert "Shared clarification" in body
    assert "Engineer" in body
    assert "Review queue" not in body
    assert "Composer" not in body
    assert f"{links[0]}/evidence/ST2-ARCH-STRINGERS.png" in body
    assert "unverified" in body.lower()


def test_history_page_can_reissue_a_sent_engineer_link(client):
    client.post("/clarifications/CLR-0004/send")
    history = client.get("/clarifications/CLR-0004").text
    assert "Re-issue local link" in history


def test_share_response_records_a_clarification_and_does_not_leak_an_engineer_link(client):
    sent = client.post("/clarifications/CLR-0004/send")
    link = _share_links(sent.text)[0]
    client.get(link)
    response = client.post(link + "/respond",
                           data={"option_id": "CONFIRM-ARCHITECTURAL-NOTE",
                                 "free_text": "C-07.74 is the basis.",
                                 "respondent_name": "Engineer A"})
    assert response.status_code == 200
    body = response.text
    assert "Answer recorded" in body
    assert "ENGINEER_CONFIRMATION" in body
    assert "NOT_AN_APPROVAL" in body
    assert "Share this local link" not in body
    assert "Fabrication remains blocked" in body


def test_share_referral_hides_the_new_engineer_link_from_the_recipient(client):
    sent = client.post("/clarifications/CLR-0001/send")
    link = _share_links(sent.text)[0]
    client.get(link)
    response = client.post(link + "/respond",
                           data={"option_id": "NOT-SURE-ENGINEER",
                                 "free_text": "Cannot tell on site."})
    assert response.status_code == 200
    body = response.text
    assert "Share this local link" not in body
    assert body.count('href="/share/') == 1  # only the back link to this question
    health = client.get("/health").json()
    assert health["fabrication_released"] == 0


def test_conflict_receipt_exposes_the_escalation_action(client, service):
    sent = client.post("/clarifications/CLR-0005/send")
    link = _share_links(sent.text)[0]
    client.get(link)
    response = client.post(link + "/respond",
                           data={"option_id": "APPLIES-ST2",
                                 "free_text": "I think it is the exterior stair.",
                                 "respondent_name": "Designer A"})
    assert response.status_code == 200
    assert "Conflict preserved" in response.text
    history = client.get("/clarifications/CLR-0005").text
    assert "Route to engineer" in history
    escalated = client.post("/clarifications/CLR-0005/escalate",
                            data={"reason": "Conflict needs engineer review."})
    assert escalated.status_code == 200
    assert "Share this link" in escalated.text
    clarification = service.get_clarification("CLR-0005")
    assert clarification.status == "ROUTED_TO_ENGINEER"
    assert clarification.intended_role == "ENGINEER"
    assert service.overview()["fabrication_released"] == 0


def test_owner_referral_receipt_shows_the_engineer_link_and_the_link_is_answerable(client):
    response = client.post("/review/CLR-0001/respond",
                           data={"option_id": "NOT-SURE-ENGINEER"},
                           follow_redirects=False)
    # A referral renders directly so the owner can copy the new link.
    assert response.status_code == 200
    assert "Share this local link" in response.text
    links = _share_links(response.text)
    assert links
    engineer_page = client.get(links[0])
    assert engineer_page.status_code == 200
    assert "Same continuous member" in engineer_page.text
    assert "already has a response" not in engineer_page.text
    assert "Not sure — route to engineer" not in engineer_page.text
    assert "engineer confirmation or clarification" in engineer_page.text
    answered = client.post(links[0] + "/respond",
                           data={"option_id": "SEPARATE-MEMBERS",
                                 "free_text": "Engineer confirms separate.",
                                 "respondent_name": "Engineer A"})
    assert answered.status_code == 200
    assert "Answer recorded" in answered.text
    assert "ENGINEER" in answered.text


# ======================================================================================
# Access control
# ======================================================================================
def test_unknown_token_is_404(client):
    response = client.get("/share/not-a-real-token")
    assert response.status_code == 404
    assert "SHARE_TOKEN_UNKNOWN" in response.text


def test_expired_token_is_410(client, clock):
    sent = client.post("/clarifications/CLR-0001/send")
    link = _share_links(sent.text)[0]
    clock.advance(days=8)
    response = client.get(link)
    assert response.status_code == 410
    assert "SHARE_TOKEN_EXPIRED" in response.text


def test_revoked_token_is_410(client, service):
    sent = client.post("/clarifications/CLR-0001/send")
    link = _share_links(sent.text)[0]
    clarification = service.list_clarifications()[0]
    service.revoke_token(clarification.token_ids[-1])
    response = client.get(link)
    assert response.status_code == 410
    assert "SHARE_TOKEN_REVOKED" in response.text


def test_answered_token_stays_viewable_but_cannot_respond_again(client):
    sent = client.post("/clarifications/CLR-0001/send")
    link = _share_links(sent.text)[0]
    client.get(link)
    first = client.post(link + "/respond",
                        data={"option_id": "SEPARATE-MEMBERS"})
    assert first.status_code == 200
    closed = client.get(link)
    assert closed.status_code == 200
    assert "already has a response" in closed.text
    assert "B6-S101-PLAN" in closed.text
    again = client.post(link + "/respond",
                        data={"option_id": "SAME-CONTINUOUS"})
    assert again.status_code == 409
    assert "SHARE_TOKEN_CLOSED" in again.text


def test_wrong_role_token_is_403(client, service):
    sent = client.post("/clarifications/CLR-0004/send")
    state = service.store.load()
    clarification = service.list_clarifications()[3]
    _tid, plaintext, _path = service._issue_token(
        state, clarification, ROLE_FABRICATOR, "", 3600)
    service.store.save(state)
    response = client.get(f"/share/{plaintext}")
    assert response.status_code == 403
    assert "SHARE_TOKEN_ROLE_MISMATCH" in response.text


def test_evidence_is_scoped_to_the_clarification(client):
    ok = client.get("/evidence/CLR-0001/B6-S101-PLAN.png")
    assert ok.status_code == 200
    assert ok.headers["content-type"] == "image/png"
    assert ok.content.startswith(b"\x89PNG\r\n\x1a\n")
    wrong = client.get("/evidence/CLR-0001/D31-OVERALL.png")
    assert wrong.status_code == 403
    assert "EVIDENCE_NOT_IN_CLARIFICATION" in wrong.text


def test_share_evidence_is_scoped_to_its_token(client):
    sent = client.post("/clarifications/CLR-0004/send")
    link = _share_links(sent.text)[0]
    ok = client.get(link + "/evidence/ST2-ARCH-STRINGERS.png")
    assert ok.status_code == 200
    wrong = client.get(link + "/evidence/B6-S101-PLAN.png")
    assert wrong.status_code == 403


def test_security_headers_are_present(client):
    response = client.get("/")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
    csp = response.headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "img-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def test_health_reports_no_release_and_no_external_side_effects(client):
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert health["evidence_crops"] == 25
    assert health["fabrication_released"] == 0
    assert health["approval_granted"] is False
    assert health["email_sent"] is False
    assert health["production_writes"] is False
