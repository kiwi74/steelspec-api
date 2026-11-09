"""M1.56H10 — the local FastAPI surface.

Routes only compose service calls and render records. They compute no
engineering status, apply no fallback and carry no approval path.

Owner routes are bound to loopback by `demo.py`. Recipient routes use a local
share token that is scoped to one clarification and one role. Every response
carries no-store and a restrictive content-security policy.
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.visual_clarification import render
from app.visual_clarification.domain import (
    ClarificationRefused,
    REFUSAL_EVIDENCE_NOT_IN_CLARIFICATION,
    REFUSAL_SHARE_TOKEN_CLOSED,
    REFUSAL_SHARE_TOKEN_EXPIRED,
    REFUSAL_SHARE_TOKEN_ROLE_MISMATCH,
    REFUSAL_SHARE_TOKEN_UNKNOWN,
    REFUSAL_SHARE_TOKEN_REVOKED,
    ROLE_LABELS,
    STATUS_ACCEPTED,
    STATUS_REJECTED,
    STATUS_REVIEW_REQUIRED,
)
from app.visual_clarification.service import ClarificationService, ResponseResult

__all__ = ["create_app"]

_STATUS_FOR_REFUSAL = {
    REFUSAL_SHARE_TOKEN_UNKNOWN: 404,
    REFUSAL_SHARE_TOKEN_REVOKED: 410,
    REFUSAL_SHARE_TOKEN_EXPIRED: 410,
    REFUSAL_SHARE_TOKEN_CLOSED: 409,
    REFUSAL_SHARE_TOKEN_ROLE_MISMATCH: 403,
    "CLARIFICATION_NOT_FOUND": 404,
    "ROLE_NOT_PERMITTED": 403,
    "OWNER_CANNOT_ANSWER_ENGINEERING": 403,
    "EVIDENCE_NOT_IN_CLARIFICATION": 403,
    "APPROVAL_NOT_PERMITTED": 403,
}


def create_app(service: ClarificationService) -> FastAPI:
    app = FastAPI(title="SteelSpec Visual Clarifications", docs_url=None,
                  redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        return response

    @app.exception_handler(ClarificationRefused)
    async def refusal_handler(request: Request, error: ClarificationRefused):
        status = _STATUS_FOR_REFUSAL.get(error.code, 400)
        return HTMLResponse(
            render.render_error(error.code, error.message, status),
            status_code=status)

    def _urls(clarification_id: str, evidence):
        return {ref.evidence_id:
                f"/evidence/{quote(clarification_id)}/{quote(ref.evidence_id)}.png"
                for ref in evidence}

    def _share_urls(token: str, evidence):
        return {ref.evidence_id:
                f"/share/{quote(token)}/evidence/{quote(ref.evidence_id)}.png"
                for ref in evidence}

    def _receipt_result(service: ClarificationService, decision_id: str
                        ) -> ResponseResult:
        decision = service.get_decision(decision_id)
        clarification = service.get_clarification(decision.clarification_id)
        overview = service.overview()
        return ResponseResult(
            clarification=clarification,
            decision=decision,
            model_before=decision.model_before,
            model_after=decision.model_after,
            invalidated_checks=decision.invalidated_checks,
            conflict=decision.conflict_status != "NONE",
            share_token=None,
            share_path=None,
            next_clarification_id=overview.get("current_clarification_id"),
        )

    # ------------------------------------------------------------------
    # Owner review surface
    # ------------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    def project_page():
        overview = service.overview()
        current_id = overview.get("current_clarification_id")
        current = service.get_clarification(current_id) if current_id else None
        evidence = service.evidence(current_id) if current_id else ()
        urls = _urls(current_id, evidence) if current_id else {}
        return HTMLResponse(render.render_project(overview, current, evidence, urls))

    @app.get("/review/{clarification_id}", response_class=HTMLResponse)
    def question_page(clarification_id: str):
        clarification = service.get_clarification(clarification_id)
        evidence = service.evidence(clarification_id)
        return HTMLResponse(render.render_question(
            clarification, evidence, _urls(clarification_id, evidence),
            service.decisions(clarification_id)))

    @app.post("/review/{clarification_id}/respond")
    async def respond_owner(clarification_id: str, request: Request):
        form = await request.form()
        result = service.respond_as_owner(
            clarification_id,
            str(form.get("option_id") or ""),
            str(form.get("free_text") or ""),
            str(form.get("respondent_name") or "Local project owner"))
        if result.share_path:
            clarification = service.get_clarification(clarification_id)
            evidence = service.evidence(clarification_id)
            return HTMLResponse(render.render_receipt(
                result, clarification, evidence,
                _urls(clarification_id, evidence), owner=True))
        return RedirectResponse(
            f"/receipt/{quote(result.decision.decision_id)}", status_code=303)

    @app.get("/receipt/{decision_id}", response_class=HTMLResponse)
    def receipt_page(decision_id: str):
        result = _receipt_result(service, decision_id)
        clarification = result.clarification
        evidence = service.evidence(clarification.clarification_id)
        return HTMLResponse(render.render_receipt(
            result, clarification, evidence,
            _urls(clarification.clarification_id, evidence), owner=True))

    @app.get("/clarifications/{clarification_id}", response_class=HTMLResponse)
    def clarification_history(clarification_id: str):
        clarification = service.get_clarification(clarification_id)
        evidence = service.evidence(clarification_id)
        return HTMLResponse(render.render_history(
            clarification, evidence, _urls(clarification_id, evidence),
            service.decisions(clarification_id)))

    @app.get("/history", response_class=HTMLResponse)
    def all_history():
        return HTMLResponse(render.render_decision_index(service.all_decisions()))

    @app.get("/compose", response_class=HTMLResponse)
    def composer_page():
        return HTMLResponse(render.render_composer(service.list_clarifications()))

    @app.post("/compose")
    def compose_again():
        service.compose_all()
        return RedirectResponse("/compose", status_code=303)

    @app.post("/clarifications/{clarification_id}/edit")
    async def edit_clarification(clarification_id: str, request: Request):
        form = await request.form()
        service.edit_question(
            clarification_id,
            str(form.get("question") or ""),
            str(form.get("why") or ""),
            str(form.get("information_needed") or ""))
        return RedirectResponse("/compose", status_code=303)

    @app.post("/clarifications/{clarification_id}/send")
    def send_clarification(clarification_id: str):
        clarification, _token, path = service.send(clarification_id)
        return HTMLResponse(render.render_sent(clarification, path))

    @app.post("/clarifications/{clarification_id}/reissue")
    def reissue_clarification(clarification_id: str):
        clarification, _token, path = service.reissue_link(clarification_id)
        return HTMLResponse(render.render_sent(clarification, path))

    @app.post("/clarifications/{clarification_id}/escalate")
    async def escalate_clarification(clarification_id: str, request: Request):
        form = await request.form()
        clarification, _token, path = service.escalate(
            clarification_id, str(form.get("reason") or ""))
        return HTMLResponse(render.render_sent(clarification, path))

    @app.get("/evidence/{clarification_id}/{evidence_id}.png")
    def evidence_image(clarification_id: str, evidence_id: str):
        clarification = service.get_clarification(clarification_id)
        if evidence_id not in clarification.evidence_ids:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_NOT_IN_CLARIFICATION,
                "that crop is not evidence for this clarification.")
        return Response(service.pack.crop_bytes(evidence_id),
                        media_type="image/png")

    # ------------------------------------------------------------------
    # Shared clarification surface
    # ------------------------------------------------------------------
    @app.get("/share/{token}", response_class=HTMLResponse)
    def share_page(token: str):
        view = service.share_view(token)
        clarification = view.clarification
        evidence = service.pack.refs(clarification.evidence_ids)
        return HTMLResponse(render.render_share(
            clarification, evidence, _share_urls(token, evidence),
            view.role, token, view.recipient_label, view.expires_at,
            service.decisions(clarification.clarification_id)))

    @app.post("/share/{token}/respond")
    async def respond_share(token: str, request: Request):
        form = await request.form()
        result = service.respond_with_token(
            token, str(form.get("option_id") or ""),
            str(form.get("free_text") or ""),
            str(form.get("respondent_name") or ""))
        clarification = service.get_clarification(result.clarification.clarification_id)
        evidence = service.pack.refs(clarification.evidence_ids)
        return HTMLResponse(render.render_share_receipt(
            result, clarification, evidence, _share_urls(token, evidence), token))

    @app.get("/share/{token}/receipt/{decision_id}", response_class=HTMLResponse)
    def share_receipt(token: str, decision_id: str):
        view = service.share_view(token)
        result = _receipt_result(service, decision_id)
        if result.decision.clarification_id != view.clarification.clarification_id:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_NOT_IN_CLARIFICATION,
                "that decision belongs to another clarification.")
        evidence = service.pack.refs(result.clarification.evidence_ids)
        return HTMLResponse(render.render_share_receipt(
            result, result.clarification, evidence,
            _share_urls(token, evidence), token))

    @app.get("/share/{token}/evidence/{evidence_id}.png")
    def share_evidence_image(token: str, evidence_id: str):
        view = service.share_view(token)
        if evidence_id not in view.clarification.evidence_ids:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_NOT_IN_CLARIFICATION,
                "that crop is not evidence for this shared clarification.")
        return Response(service.pack.crop_bytes(evidence_id),
                        media_type="image/png")

    @app.get("/health")
    def health():
        overview = service.overview()
        service.assert_no_release()
        return JSONResponse({
            "status": "ok",
            "project_id": overview["project"]["project_id"],
            "evidence_crops": len(service.pack.ids()),
            "open_questions": overview["open_count"],
            "accepted": overview["accepted"],
            "review_required": overview["review_required"],
            "fabrication_released": overview["fabrication_released"],
            "store": str(service.store.path),
            "approval_granted": False,
            "email_sent": False,
            "production_writes": False,
        })

    @app.get("/favicon.ico")
    def favicon():
        return Response(status_code=204)

    return app
