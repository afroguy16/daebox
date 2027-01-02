"""FastAPI application for Daebox."""

from __future__ import annotations

import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from datetime import datetime, timezone
from email.utils import parseaddr
from typing import Any, Dict, List, Literal, Optional

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from .auth import (
    SESSION_COOKIE_NAME,
    generate_agent_token,
    hash_token,
    sign_admin_cookie,
    verify_admin_cookie,
)
from .config import Settings
from .db import InboxStore
from .parser import MAILBOX_RE, extract_links, extract_otps, html_to_text, normalize_recipient
from .web.ui import render_agents_html, render_audit_html, render_inbox_html, render_login_html


class AuthResultRecord(BaseModel):
    result: Literal["pass", "fail", "softfail", "neutral", "none", "temperror", "permerror"]
    properties: Dict[str, str] = Field(default_factory=dict)


class IngestPayload(BaseModel):
    recipient: str = Field(..., min_length=3, max_length=320)
    sender: str = Field(..., min_length=1, max_length=320)
    subject: str = Field(default="", max_length=1000)
    text_body: str = Field(default="", max_length=500_000)
    html_body: str = Field(default="", max_length=1_000_000)
    message_id: str = Field(default="", max_length=512)
    spf_result: Literal["pass", "fail", "softfail", "neutral", "none", "temperror", "permerror", "unavailable"] = "unavailable"
    dkim_result: Literal["pass", "fail", "softfail", "neutral", "none", "temperror", "permerror", "unavailable"] = "unavailable"
    spf_results: List[AuthResultRecord] = Field(default_factory=list)
    dkim_results: List[AuthResultRecord] = Field(default_factory=list)


class AgentCreatePayload(BaseModel):
    mailbox: str = Field(..., min_length=1, max_length=64)
    display_name: str = Field(default="", max_length=120)


class AdminLoginPayload(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)


class PurgePayload(BaseModel):
    older_than_days: int = Field(default=30, ge=0, le=3650)
    mailbox: Optional[str] = Field(default=None, max_length=64)


_MAX_TRACKED_LOGIN_IPS = 1024
_LOGIN_WINDOW_SECONDS = 60.0
_LOGGER = logging.getLogger(__name__)


def _event_envelope(payload: IngestPayload, links: List[str], received_at: float) -> Optional[Dict[str, Any]]:
    """Normalize an ingested email to Ovue's exact eight-field event contract."""
    _, sender = parseaddr(payload.sender)
    sender = sender.strip().lower()
    if "@" not in sender:
        return None
    sender_domain = sender.rsplit("@", 1)[1].strip()
    if not sender_domain:
        return None

    subject = payload.subject.strip()[:4096]
    resource_urls = links[:50]
    domain = sender_domain.lower()
    subject_lower = subject.lower()
    if domain == "atlassian.net" or domain.endswith(".atlassian.net") or domain in {
        "atlassian.com", "mailer.atlassian.com"
    }:
        if any("/wiki/" in url for url in resource_urls) or "confluence" in subject_lower:
            provider, event_type = "atlassian", "confluence_mention"
        elif any("/browse/" in url for url in resource_urls) or "jira" in subject_lower:
            provider, event_type = "atlassian", "jira_mention_or_assign"
        else:
            provider, event_type = "atlassian", "atlassian_notification"
    else:
        provider, event_type = domain or "email", "email_received"

    # SPF and DKIM must both pass, and every reported identity/signature must pass.
    sender_verified = (
        payload.spf_result == "pass"
        and payload.dkim_result == "pass"
        and all(item.result == "pass" for item in payload.spf_results)
        and all(item.result == "pass" for item in payload.dkim_results)
    )
    occurred_at = datetime.fromtimestamp(received_at, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "source": "email",
        "provider": provider,
        "event_type": event_type,
        "sender_domain": domain,
        "sender_verified": sender_verified,
        "subject": subject,
        "resource_urls": resource_urls,
        "occurred_at": occurred_at,
    }


def _post_event_webhook(url: str, secret: str, envelope: Dict[str, Any]) -> None:
    """Best-effort event delivery; persistence does not depend on downstream availability."""
    try:
        headers = {"Content-Type": "application/json", "User-Agent": "Daebox/0.1"}
        if secret:
            headers["X-Ovue-Secret"] = secret
        request = urllib.request.Request(
            url,
            data=json.dumps(envelope).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            if not 200 <= response.status < 300:
                _LOGGER.warning("Ovue event webhook returned HTTP %s", response.status)
    except urllib.error.HTTPError as exc:
        _LOGGER.warning("Ovue event webhook returned HTTP %s", exc.code)
    except Exception as exc:
        _LOGGER.warning("Ovue event webhook delivery failed (%s)", type(exc).__name__)


def _client_ip(request: Request) -> str:
    """Resolve the caller IP, honoring standard reverse-proxy headers."""
    for header in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
        raw = request.headers.get(header, "").strip()
        if raw:
            return raw.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_https_request(request: Request, app_env: str) -> bool:
    """Return True when the request arrived over HTTPS or runs in production."""
    if request.url.scheme == "https":
        return True
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return forwarded_proto == "https" or app_env in {"production", "prod"}


def _sync_mailbox_provision(cfg: Settings, action: str, mailbox: str, address: str) -> None:
    """Notify an optional external provisioning hook (e.g. host gateway) on mailbox create/revoke."""
    if not cfg.provision_webhook_url:
        return
    headers = {"Content-Type": "application/json", "User-Agent": "Daebox/0.1"}
    if cfg.provision_webhook_secret:
        headers["X-Webhook-Secret"] = cfg.provision_webhook_secret
        headers["X-Host-Secret"] = cfg.provision_webhook_secret
    req = urllib.request.Request(
        cfg.provision_webhook_url,
        data=json.dumps({"action": action, "mailbox": mailbox, "address": address}).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if not 200 <= resp.status < 300:
                raise HTTPException(status_code=502, detail=f"Mailbox provisioning hook failed ({resp.status})")
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Mailbox provisioning hook rejected ({exc.code})") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise HTTPException(status_code=502, detail="Mailbox provisioning hook unreachable") from exc


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    store = InboxStore(cfg.database_path)
    app = FastAPI(title="Daebox", version="0.1.0")
    login_failures: Dict[str, deque[float]] = defaultdict(deque)

    def require_webhook(x_webhook_secret: str = Header(default="")) -> None:
        if not secrets.compare_digest(x_webhook_secret, cfg.webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid webhook secret")

    def require_agent(authorization: str = Header(default="")) -> Dict[str, Any]:
        if not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        raw_token = authorization[7:].strip()
        if not raw_token:
            raise HTTPException(status_code=401, detail="Empty Bearer token")
        agent = store.get_agent_by_token_hash(hash_token(raw_token))
        if not agent:
            raise HTTPException(status_code=401, detail="Invalid or revoked agent token")
        return agent

    def require_admin(request: Request, x_admin_token: str = Header(default="")) -> None:
        if x_admin_token and secrets.compare_digest(x_admin_token, cfg.admin_password):
            return
        cookie = request.cookies.get(SESSION_COOKIE_NAME, "")
        if verify_admin_cookie(cookie, cfg.session_secret):
            return
        raise HTTPException(status_code=401, detail="Admin authentication required")

    def is_admin_authenticated(request: Request) -> bool:
        cookie = request.cookies.get(SESSION_COOKIE_NAME, "")
        return bool(cookie and verify_admin_cookie(cookie, cfg.session_secret))

    @app.get("/health")
    def health() -> Dict[str, str]:
        return {"status": "ok", "domain": cfg.allowed_domain}

    @app.get("/login", response_model=None)
    def login_page(request: Request) -> Response:
        if is_admin_authenticated(request):
            return RedirectResponse(url="/", status_code=302)
        return HTMLResponse(render_login_html(cfg.allowed_domain))

    @app.get("/", response_model=None)
    def index(request: Request) -> Response:
        if not is_admin_authenticated(request):
            return RedirectResponse(url="/login", status_code=302)
        return HTMLResponse(render_inbox_html(cfg.allowed_domain))

    @app.get("/agents", response_model=None)
    def agents_page(request: Request) -> Response:
        if not is_admin_authenticated(request):
            return RedirectResponse(url="/login", status_code=302)
        return HTMLResponse(render_agents_html(cfg.allowed_domain))

    @app.get("/audit", response_model=None)
    def audit_page(request: Request) -> Response:
        if not is_admin_authenticated(request):
            return RedirectResponse(url="/login", status_code=302)
        return HTMLResponse(render_audit_html(cfg.allowed_domain))

    @app.post("/api/ingest", dependencies=[Depends(require_webhook)])
    def ingest_email(payload: IngestPayload, background_tasks: BackgroundTasks) -> Dict[str, Any]:
        try:
            mailbox, delivered_to = normalize_recipient(payload.recipient, cfg.allowed_domain)
        except ValueError as exc:
            store.record_ingest_event(
                recipient=payload.recipient.strip(),
                sender=payload.sender.strip(),
                subject=payload.subject.strip(),
                status="rejected",
                detail=str(exc),
            )
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        effective_text = payload.text_body if payload.text_body.strip() else html_to_text(payload.html_body)
        otps = extract_otps(payload.subject, effective_text, payload.html_body)
        links = extract_links(effective_text, payload.html_body)
        external_id = payload.message_id.strip() or None
        msg_id, created = store.insert_message(
            mailbox=mailbox,
            delivered_to=delivered_to,
            sender=payload.sender.strip(),
            subject=payload.subject.strip(),
            text_body=effective_text,
            html_body=payload.html_body,
            otps=otps,
            links=links,
            external_id=external_id,
            spf_result=payload.spf_result,
            dkim_result=payload.dkim_result,
            spf_results=[result.model_dump() for result in payload.spf_results],
            dkim_results=[result.model_dump() for result in payload.dkim_results],
        )
        status = "stored" if created else "duplicate"
        store.record_ingest_event(
            recipient=delivered_to,
            sender=payload.sender.strip(),
            subject=payload.subject.strip(),
            status=status,
            detail=f"mailbox={mailbox} id={msg_id}",
        )
        if created and cfg.event_webhook_url:
            message = store.get_message(msg_id, mailbox)
            if message:
                envelope = _event_envelope(payload, message["links"], float(message["received_at"]))
                if envelope is None:
                    _LOGGER.warning("Skipping Ovue event webhook because sender address has no domain")
                else:
                    background_tasks.add_task(
                        _post_event_webhook,
                        cfg.event_webhook_url,
                        cfg.event_webhook_secret,
                        envelope,
                    )
        return {"status": status, "id": msg_id, "mailbox": mailbox, "delivered_to": delivered_to}

    @app.get("/api/messages")
    def list_agent_messages(
        alias: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 20,
        unread_only: bool = False,
        since: Optional[float] = None,
        sender: Optional[str] = None,
        agent: Dict[str, Any] = Depends(require_agent),
    ) -> Dict[str, Any]:
        msgs = store.list_messages(
            mailbox=agent["mailbox"],
            alias=alias,
            query=q,
            limit=limit,
            unread_only=unread_only,
            since=since,
            sender=sender,
        )
        return {"mailbox": agent["mailbox"], "count": len(msgs), "messages": msgs}

    @app.get("/api/messages/latest")
    def get_latest_message(
        alias: Optional[str] = None,
        q: Optional[str] = None,
        unread_only: bool = False,
        since: Optional[float] = None,
        sender: Optional[str] = None,
        agent: Dict[str, Any] = Depends(require_agent),
    ) -> Dict[str, Any]:
        msgs = store.list_messages(
            mailbox=agent["mailbox"],
            alias=alias,
            query=q,
            limit=1,
            unread_only=unread_only,
            since=since,
            sender=sender,
        )
        if not msgs:
            raise HTTPException(status_code=404, detail="No matching messages")
        return {"mailbox": agent["mailbox"], "message": msgs[0]}

    @app.get("/api/messages/{message_id}")
    def get_agent_message(message_id: int, agent: Dict[str, Any] = Depends(require_agent)) -> Dict[str, Any]:
        msg = store.get_message(message_id=message_id, mailbox=agent["mailbox"])
        if not msg:
            raise HTTPException(status_code=404, detail="Message not found")
        return {"mailbox": agent["mailbox"], "message": msg}

    @app.post("/api/messages/{message_id}/consume")
    def consume_agent_message(message_id: int, agent: Dict[str, Any] = Depends(require_agent)) -> Dict[str, Any]:
        msg = store.consume_message(message_id=message_id, mailbox=agent["mailbox"])
        if not msg:
            raise HTTPException(status_code=404, detail="Message not found")
        return {"status": "consumed", "mailbox": agent["mailbox"], "message": msg}

    @app.post("/api/admin/login")
    def admin_login(payload: AdminLoginPayload, request: Request, response: Response) -> Dict[str, Any]:
        client_ip = _client_ip(request)
        now = time.monotonic()
        if len(login_failures) > _MAX_TRACKED_LOGIN_IPS:
            stale = [ip for ip, dq in login_failures.items() if not dq or now - dq[-1] > _LOGIN_WINDOW_SECONDS]
            for ip in stale:
                login_failures.pop(ip, None)
            while len(login_failures) > _MAX_TRACKED_LOGIN_IPS:
                oldest_ip = min(login_failures, key=lambda ip: login_failures[ip][-1] if login_failures[ip] else 0.0)
                login_failures.pop(oldest_ip, None)

        attempts = login_failures[client_ip]
        while attempts and now - attempts[0] > _LOGIN_WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= 5:
            raise HTTPException(status_code=429, detail="Too many login attempts; try again in 1 minute")
        if not secrets.compare_digest(payload.password, cfg.admin_password):
            attempts.append(now)
            raise HTTPException(status_code=401, detail="Invalid password")
        login_failures.pop(client_ip, None)
        cookie_val = sign_admin_cookie(cfg.session_secret)
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=cookie_val,
            httponly=True,
            secure=_is_https_request(request, cfg.app_env),
            samesite="lax",
            max_age=86400 * 7,
        )
        return {"authenticated": True}

    @app.post("/api/admin/logout")
    def admin_logout(response: Response) -> Dict[str, Any]:
        response.delete_cookie(SESSION_COOKIE_NAME)
        return {"authenticated": False}

    @app.get("/api/admin/session", dependencies=[Depends(require_admin)])
    def admin_session() -> Dict[str, Any]:
        return {"authenticated": True}

    @app.get("/api/admin/agents", dependencies=[Depends(require_admin)])
    def admin_list_agents() -> Dict[str, Any]:
        return {"agents": store.list_agents()}

    @app.post("/api/admin/agents", dependencies=[Depends(require_admin)])
    def admin_issue_agent(payload: AgentCreatePayload) -> Dict[str, Any]:
        mailbox = payload.mailbox.strip().lower()
        if not MAILBOX_RE.match(mailbox):
            raise HTTPException(status_code=400, detail="Invalid mailbox name")
        address = f"{mailbox}@{cfg.allowed_domain}"
        _sync_mailbox_provision(cfg, "provision", mailbox, address)
        display_name = payload.display_name.strip() or mailbox
        raw_token = generate_agent_token(mailbox)
        record = store.upsert_agent(mailbox=mailbox, display_name=display_name, token_hash=hash_token(raw_token))
        return {**record, "token": raw_token, "address": address}

    @app.delete("/api/admin/agents/{mailbox}", dependencies=[Depends(require_admin)])
    def admin_revoke_agent(mailbox: str) -> Dict[str, Any]:
        target = mailbox.strip().lower()
        ok = store.revoke_agent(target)
        if not ok:
            raise HTTPException(status_code=404, detail="Active agent not found")
        _sync_mailbox_provision(cfg, "revoke", target, f"{target}@{cfg.allowed_domain}")
        return {"status": "revoked", "mailbox": target}

    @app.get("/api/admin/messages", dependencies=[Depends(require_admin)])
    def admin_list_messages(
        mailbox: Optional[str] = None,
        alias: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 30,
        unread_only: bool = False,
    ) -> Dict[str, Any]:
        msgs = store.list_messages(
            mailbox=mailbox, alias=alias, query=q, limit=limit, unread_only=unread_only
        )
        return {"count": len(msgs), "messages": msgs}

    @app.post("/api/admin/messages/{message_id}/consume", dependencies=[Depends(require_admin)])
    def admin_consume_message(message_id: int) -> Dict[str, Any]:
        msg = store.consume_message(message_id=message_id)
        if not msg:
            raise HTTPException(status_code=404, detail="Message not found")
        return {"status": "consumed", "message": msg}

    @app.delete("/api/admin/messages/{message_id}", dependencies=[Depends(require_admin)])
    def admin_delete_message(message_id: int) -> Dict[str, Any]:
        if not store.delete_message(message_id):
            raise HTTPException(status_code=404, detail="Message not found")
        return {"status": "deleted", "id": message_id}

    @app.post("/api/admin/messages/purge", dependencies=[Depends(require_admin)])
    def admin_purge_messages(payload: PurgePayload) -> Dict[str, Any]:
        target_box = payload.mailbox.strip().lower() if payload.mailbox else None
        deleted = store.purge_messages(older_than_days=payload.older_than_days, mailbox=target_box)
        return {"status": "ok", "deleted": deleted}

    @app.get("/api/admin/events", dependencies=[Depends(require_admin)])
    def admin_list_events(limit: int = 30) -> Dict[str, Any]:
        return {"events": store.list_ingest_events(limit=limit)}

    return app


def get_app() -> FastAPI:
    return create_app()


app = create_app() if os.getenv("INBOX_WEBHOOK_SECRET") else None
