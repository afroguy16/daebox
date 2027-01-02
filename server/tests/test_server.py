"""Unit and API tests for Daebox."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import SESSION_COOKIE_NAME, sign_admin_cookie
from app.config import Settings
from app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        app_env="test",
        database_path=str(tmp_path / "test_inbox.sqlite3"),
        webhook_secret="test-webhook-secret",
        admin_password="test-admin-password-123",
        session_secret="test-session-secret-0123456789abcdef",
        allowed_domain="agent.example.com",
    )
    return TestClient(create_app(settings))


def test_ingest_alias_otp_and_cross_agent_isolation(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # 0. Unauthenticated / redirects to /login; /login and authenticated routes render focused views
    unauth = client.get("/", follow_redirects=False)
    assert unauth.status_code == 302
    assert unauth.headers["location"] == "/login"
    login_page = client.get("/login")
    assert login_page.status_code == 200
    assert "@agent.example.com" in login_page.text
    assert client.post("/api/admin/login", json={"password": "test-admin-password-123"}).status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/agents").status_code == 200
    assert client.get("/audit").status_code == 200

    # 1. Issue tokens for akpan and timi as admin
    r1 = client.post(
        "/api/admin/agents",
        headers={"X-Admin-Token": "test-admin-password-123"},
        json={"mailbox": "akpan", "display_name": "Akpan"},
    )
    assert r1.status_code == 200
    akpan_token = r1.json()["token"]

    r2 = client.post(
        "/api/admin/agents",
        headers={"X-Admin-Token": "test-admin-password-123"},
        json={"mailbox": "timi", "display_name": "Timi"},
    )
    assert r2.status_code == 200
    timi_token = r2.json()["token"]

    # 2. Ingest an email to akpan+gh1@agent.example.com
    ing = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={
            "recipient": "Akpan <akpan+gh1@agent.example.com>",
            "sender": "noreply@github.com",
            "subject": "Verify your email",
            "text_body": "Your verification code is 482910. Click https://github.com/verify?t=abc.",
            "html_body": "",
        },
    )
    assert ing.status_code == 200
    body = ing.json()
    assert body["mailbox"] == "akpan"
    assert body["delivered_to"] == "akpan+gh1@agent.example.com"
    msg_id = body["id"]

    # 3. Akpan can read latest message, OTP, and link
    latest = client.get("/api/messages/latest", headers={"Authorization": f"Bearer {akpan_token}"})
    assert latest.status_code == 200
    msg = latest.json()["message"]
    assert msg["otps"] == ["482910"]
    assert msg["links"] == ["https://github.com/verify?t=abc"]

    # 4. Timi cannot see Akpan's messages (even by direct ID)
    timi_list = client.get("/api/messages", headers={"Authorization": f"Bearer {timi_token}"})
    assert timi_list.status_code == 200
    assert timi_list.json()["count"] == 0

    timi_direct = client.get(f"/api/messages/{msg_id}", headers={"Authorization": f"Bearer {timi_token}"})
    assert timi_direct.status_code == 404


def test_rejects_bad_webhook_secret_bad_domain_and_revoked_token(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    bad_wh = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "wrong"},
        json={"recipient": "akpan@agent.example.com", "sender": "a@b.com", "subject": "hi"},
    )
    assert bad_wh.status_code == 401

    bad_dom = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={"recipient": "akpan@other.example", "sender": "a@b.com", "subject": "hi"},
    )
    assert bad_dom.status_code == 400

    issued = client.post(
        "/api/admin/agents",
        headers={"X-Admin-Token": "test-admin-password-123"},
        json={"mailbox": "titi"},
    ).json()["token"]

    rev = client.delete("/api/admin/agents/titi", headers={"X-Admin-Token": "test-admin-password-123"})
    assert rev.status_code == 200

    denied = client.get("/api/messages", headers={"Authorization": f"Bearer {issued}"})
    assert denied.status_code == 401


def test_html_fallback_consume_and_admin_audit(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    admin_hdr = {"X-Admin-Token": "test-admin-password-123"}

    akpan_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "akpan"}).json()["token"]
    timi_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "timi"}).json()["token"]

    # HTML-only email (empty text_body) should populate text_body fallback, OTP, and unescaped href link
    ing = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={
            "recipient": "akpan@agent.example.com",
            "sender": "auth@example.com",
            "subject": "Confirm login",
            "text_body": "",
            "html_body": "<html><body><p>Code: <b>918273</b></p><a href='https://example.com/verify?a=1&amp;b=2'>Verify</a></body></html>",
        },
    )
    assert ing.status_code == 200
    msg_id = ing.json()["id"]

    # Rejected event should appear in audit log too
    bad = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={"recipient": "nobody@bad.example", "sender": "x@y.com", "subject": "nope"},
    )
    assert bad.status_code == 400

    latest = client.get("/api/messages/latest?unread_only=true", headers={"Authorization": f"Bearer {akpan_tok}"})
    assert latest.status_code == 200
    msg = latest.json()["message"]
    assert "918273" in msg["otps"]
    assert "https://example.com/verify?a=1&b=2" in msg["links"]
    assert "Code: 918273" in msg["text_body"]

    # Timi cannot consume Akpan's message
    assert client.post(f"/api/messages/{msg_id}/consume", headers={"Authorization": f"Bearer {timi_tok}"}).status_code == 404

    # Akpan consumes message -> unread_only=true now returns 404
    cons = client.post(f"/api/messages/{msg_id}/consume", headers={"Authorization": f"Bearer {akpan_tok}"})
    assert cons.status_code == 200
    assert cons.json()["message"]["consumed_at"] is not None
    assert client.get("/api/messages/latest?unread_only=true", headers={"Authorization": f"Bearer {akpan_tok}"}).status_code == 404

    # Admin audit events & delete
    ev = client.get("/api/admin/events", headers=admin_hdr)
    assert ev.status_code == 200
    statuses = [e["status"] for e in ev.json()["events"]]
    assert "stored" in statuses and "rejected" in statuses

    assert client.delete(f"/api/admin/messages/{msg_id}", headers=admin_hdr).status_code == 200
    assert client.get("/api/admin/messages", headers=admin_hdr).json()["count"] == 0


def test_sender_filter_and_login_rate_limit(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    admin_hdr = {"X-Admin-Token": "test-admin-password-123"}
    akpan_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "akpan"}).json()["token"]

    client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={"recipient": "akpan@agent.example.com", "sender": "noreply@github.com", "subject": "GH"},
    )
    client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={"recipient": "akpan@agent.example.com", "sender": "spam@evil.example", "subject": "Spam"},
    )

    gh = client.get("/api/messages/latest?sender=github.com", headers={"Authorization": f"Bearer {akpan_tok}"})
    assert gh.status_code == 200
    assert gh.json()["message"]["sender"] == "noreply@github.com"

    for _ in range(5):
        assert client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    assert client.post("/api/admin/login", json={"password": "wrong"}).status_code == 429


def test_webhook_idempotency_proxy_rate_limit_secure_cookie_and_otp_filtering(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    admin_hdr = {"X-Admin-Token": "test-admin-password-123"}
    akpan_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "akpan"}).json()["token"]
    timi_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "timi"}).json()["token"]

    # 1. Webhook idempotency: same message_id to same mailbox deduplicates; different mailbox still stores
    payload = {
        "recipient": "akpan@agent.example.com",
        "sender": "noreply@example.com",
        "subject": "Sign in",
        "text_body": "Copyright 2026. Date 2026-12-06. Your verification code is 739104. Ref https://example.com/u/99887766",
        "message_id": "<msg-123@example.com>",
    }
    first = client.post("/api/ingest", headers={"X-Webhook-Secret": "test-webhook-secret"}, json=payload)
    assert first.status_code == 200
    assert first.json()["status"] == "stored"

    dup = client.post("/api/ingest", headers={"X-Webhook-Secret": "test-webhook-secret"}, json=payload)
    assert dup.status_code == 200
    assert dup.json()["status"] == "duplicate"
    assert dup.json()["id"] == first.json()["id"]

    other = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={**payload, "recipient": "timi@agent.example.com"},
    )
    assert other.status_code == 200
    assert other.json()["status"] == "stored"
    assert other.json()["id"] != first.json()["id"]

    assert client.get("/api/messages", headers={"Authorization": f"Bearer {akpan_tok}"}).json()["count"] == 1
    assert client.get("/api/messages", headers={"Authorization": f"Bearer {timi_tok}"}).json()["count"] == 1

    # 2. Smart OTP extraction: ignores 2026, 2026-12-06, and URL digits; keeps 739104
    msg = client.get("/api/messages/latest", headers={"Authorization": f"Bearer {akpan_tok}"}).json()["message"]
    assert msg["otps"] == ["739104"]

    # 3. Proxy-aware rate limit & Secure cookie over X-Forwarded-Proto: https
    for _ in range(5):
        r = client.post("/api/admin/login", headers={"X-Forwarded-For": "1.2.3.4"}, json={"password": "wrong"})
        assert r.status_code == 401
    assert client.post("/api/admin/login", headers={"X-Forwarded-For": "1.2.3.4"}, json={"password": "wrong"}).status_code == 429


def test_messages_expose_stored_spf_and_dkim_results_without_cross_mailbox_access(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    admin_hdr = {"X-Admin-Token": "test-admin-password-123"}
    akpan_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "akpan"}).json()["token"]
    timi_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "timi"}).json()["token"]
    webhook_hdr = {"X-Webhook-Secret": "test-webhook-secret"}

    payloads = [
        {
            "spf_result": "pass",
            "dkim_result": "pass",
            "spf_results": [
                {"result": "pass", "properties": {"smtp.helo": "mail.example.net"}},
                {"result": "softfail", "properties": {"smtp.mailfrom": "sender@example.net"}},
            ],
            "dkim_results": [
                {"result": "pass", "properties": {"header.d": "example.net", "header.s": "one"}},
                {"result": "fail", "properties": {"header.d": "other.example.net", "header.s": "two"}},
            ],
        },
        {"spf_result": "fail", "dkim_result": "temperror"},
        {},
    ]
    for index, result_fields in enumerate(payloads):
        response = client.post(
            "/api/ingest",
            headers=webhook_hdr,
            json={
                "recipient": "akpan@agent.example.com",
                "sender": "sender@example.net",
                "subject": f"message {index}",
                **result_fields,
            },
        )
        assert response.status_code == 200

    listed = client.get("/api/messages", headers={"Authorization": f"Bearer {akpan_tok}"})
    assert listed.status_code == 200
    messages = {message["subject"]: message for message in listed.json()["messages"]}
    assert messages["message 0"]["spf_result"] == "pass"
    assert messages["message 0"]["dkim_result"] == "pass"
    assert messages["message 0"]["spf_results"] == payloads[0]["spf_results"]
    assert messages["message 0"]["dkim_results"] == payloads[0]["dkim_results"]
    assert messages["message 1"]["spf_result"] == "fail"
    assert messages["message 1"]["dkim_result"] == "temperror"
    assert messages["message 2"]["spf_result"] == "unavailable"
    assert messages["message 2"]["dkim_result"] == "unavailable"
    assert messages["message 2"]["spf_results"] == []
    assert messages["message 2"]["dkim_results"] == []

    assert client.get("/api/messages", headers={"Authorization": f"Bearer {timi_tok}"}).json()["count"] == 0

    ok = client.post(
        "/api/admin/login",
        headers={"X-Forwarded-For": "5.6.7.8", "X-Forwarded-Proto": "https"},
        json={"password": "test-admin-password-123"},
    )
    assert ok.status_code == 200
    set_cookie = ok.headers.get("set-cookie", "")
    assert "daebox_session=" in set_cookie
    assert "Secure" in set_cookie

    # 4. Unified Daebox branding
    assert "Daebox" in client.get("/login").text


def test_health_session_logout_cookie_validation_filters_and_purge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Settings.from_env() validation
    for var in ("INBOX_WEBHOOK_SECRET", "INBOX_ADMIN_PASSWORD", "INBOX_SESSION_SECRET"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(RuntimeError):
        Settings.from_env()

    monkeypatch.setenv("INBOX_WEBHOOK_SECRET", "wh-sec")
    monkeypatch.setenv("INBOX_ADMIN_PASSWORD", "pw-sec")
    monkeypatch.setenv("INBOX_SESSION_SECRET", "sess-sec")
    cfg = Settings.from_env()
    assert cfg.webhook_secret == "wh-sec"

    client = _make_client(tmp_path)
    admin_hdr = {"X-Admin-Token": "test-admin-password-123"}

    # /health
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "domain": "agent.example.com"}

    # Tampered and expired cookies are rejected
    client.cookies.set(SESSION_COOKIE_NAME, "tampered.cookie")
    assert client.get("/api/admin/session").status_code == 401
    expired = sign_admin_cookie("test-session-secret-0123456789abcdef", expires_at=1)
    client.cookies.set(SESSION_COOKIE_NAME, expired)
    assert client.get("/api/admin/session").status_code == 401
    client.cookies.clear()

    # Login -> session -> logout
    assert client.post("/api/admin/login", json={"password": "test-admin-password-123"}).status_code == 200
    assert client.get("/api/admin/session").json() == {"authenticated": True}
    assert client.post("/api/admin/logout").json() == {"authenticated": False}
    assert client.get("/api/admin/session").status_code == 401

    # Query filters: alias, q, since, limit
    akpan_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "akpan"}).json()["token"]
    timi_tok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "timi"}).json()["token"]
    akpan_hdr = {"Authorization": f"Bearer {akpan_tok}"}
    wh_hdr = {"X-Webhook-Secret": "test-webhook-secret"}

    t0 = time.time() - 10
    client.post(
        "/api/ingest",
        headers=wh_hdr,
        json={"recipient": "akpan+gh@agent.example.com", "sender": "a@gh.com", "subject": "GitHub alert"},
    )
    t_mid = time.time()
    time.sleep(0.02)
    client.post(
        "/api/ingest",
        headers=wh_hdr,
        json={"recipient": "akpan+aws@agent.example.com", "sender": "b@aws.com", "subject": "AWS billing"},
    )
    client.post(
        "/api/ingest",
        headers=wh_hdr,
        json={"recipient": "timi@agent.example.com", "sender": "c@other.com", "subject": "Timi note"},
    )

    assert client.get("/api/messages", params={"alias": "akpan+gh@agent.example.com"}, headers=akpan_hdr).json()["count"] == 1
    assert client.get("/api/messages?q=billing", headers=akpan_hdr).json()["count"] == 1
    assert client.get(f"/api/messages?since={t_mid}", headers=akpan_hdr).json()["count"] == 1
    assert client.get(f"/api/messages?since={t0}&limit=1", headers=akpan_hdr).json()["count"] == 1

    # Purge akpan only with older_than_days=0; timi's message remains
    purge_akpan = client.post(
        "/api/admin/messages/purge",
        headers=admin_hdr,
        json={"older_than_days": 0, "mailbox": "akpan"},
    )
    assert purge_akpan.status_code == 200
    assert purge_akpan.json()["deleted"] == 2
    assert client.get("/api/messages", headers={"Authorization": f"Bearer {timi_tok}"}).json()["count"] == 1


def test_mailbox_provision_webhook_create_revoke_and_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import json
    import urllib.error
    import urllib.request

    calls: list[dict] = []
    fail_next = False

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    def fake_urlopen(req, timeout=10):
        if fail_next:
            raise urllib.error.HTTPError(req.full_url, 500, "Err", hdrs=None, fp=io.BytesIO(b"fail"))  # type: ignore[arg-type]
        calls.append({
            "url": req.full_url,
            "secret": req.get_header("X-webhook-secret"),
            "host_secret": req.get_header("X-host-secret"),
            "body": json.loads(req.data.decode("utf-8")),
        })
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    settings = Settings(
        app_env="test",
        database_path=str(tmp_path / "hook_inbox.sqlite3"),
        webhook_secret="test-webhook-secret",
        admin_password="test-admin-password-123",
        session_secret="test-session-secret-0123456789abcdef",
        allowed_domain="agent.example.com",
        provision_webhook_url="http://127.0.0.1:9090/agent-inbox/provision",
        provision_webhook_secret="gw-secret",
    )
    client = TestClient(create_app(settings))
    admin_hdr = {"X-Admin-Token": "test-admin-password-123"}

    # Provision failure blocks agent creation (502)
    fail_next = True
    bad = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "yolk"})
    assert bad.status_code == 502
    assert client.get("/api/admin/agents", headers=admin_hdr).json()["agents"] == []

    # Create & revoke call provisioning hook
    fail_next = False
    ok = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "yolk"})
    assert ok.status_code == 200
    assert calls[-1]["body"] == {"action": "provision", "mailbox": "yolk", "address": "yolk@agent.example.com"}
    assert calls[-1]["secret"] == "gw-secret"
    assert calls[-1]["host_secret"] == "gw-secret"

    rev = client.delete("/api/admin/agents/yolk", headers=admin_hdr)
    assert rev.status_code == 200
    assert calls[-1]["body"] == {"action": "revoke", "mailbox": "yolk", "address": "yolk@agent.example.com"}


def test_ingest_event_webhook_skips_when_unset(tmp_path: Path, monkeypatch) -> None:
    calls = []

    def fake_urlopen(req, timeout=5):
        calls.append(req.full_url)
        raise AssertionError("urlopen should not be called when EVENT_WEBHOOK_URL is unset")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = _make_client(tmp_path)
    resp = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={
            "recipient": "alpha@agent.example.com",
            "sender": "noreply@github.com",
            "subject": "Security alert",
            "text_body": "Inspect https://github.com/org/repo/pull/1",
            "message_id": "<evt-skip-1@github.com>",
            "spf_result": "pass",
            "dkim_result": "pass",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "stored"
    assert calls == []


def test_ingest_event_webhook_fires_exact_payload_and_verifies_auth(tmp_path: Path, monkeypatch) -> None:
    import io

    calls = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    def fake_urlopen(req, timeout=5):
        calls.append({
            "url": req.full_url,
            "secret": req.get_header("X-ovue-secret"),
            "body": json.loads(req.data.decode("utf-8")),
        })
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    settings = Settings(
        app_env="test",
        database_path=str(tmp_path / "event_inbox.sqlite3"),
        webhook_secret="test-webhook-secret",
        admin_password="test-admin-password-123",
        session_secret="test-session-secret-0123456789abcdef",
        allowed_domain="agent.example.com",
        event_webhook_url="http://127.0.0.1:8787/events",
        event_webhook_secret="ovue-secret-123",
    )
    client = TestClient(create_app(settings))

    # Verified sender (both SPF and DKIM pass)
    ok = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={
            "recipient": "Alpha@Agent.Example.Com",
            "sender": "GitHub <noreply@github.com>",
            "subject": "Review requested",
            "text_body": "See https://github.com/org/repo/pull/42",
            "message_id": "<evt-ok-1@github.com>",
            "spf_result": "pass",
            "dkim_result": "pass",
        },
    )
    assert ok.status_code == 200
    assert len(calls) == 1
    assert calls[0]["url"] == "http://127.0.0.1:8787/events"
    assert calls[0]["secret"] == "ovue-secret-123"
    body = calls[0]["body"]
    assert set(body.keys()) == {
        "source",
        "provider",
        "event_type",
        "recipient",
        "sender_domain",
        "sender_verified",
        "subject",
        "resource_urls",
        "occurred_at",
    }
    assert body["source"] == "daebox"
    assert body["provider"] == "github"
    assert body["event_type"] == "email.received"
    assert body["recipient"] == "alpha@agent.example.com"
    assert body["sender_domain"] == "github.com"
    assert body["sender_verified"] is True
    assert body["subject"] == "Review requested"
    assert body["resource_urls"] == ["https://github.com/org/repo/pull/42"]
    assert body["occurred_at"].endswith("Z")

    # Unverified sender (SPF/DKIM fail) -> sender_verified must be False
    unverified = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={
            "recipient": "alpha@agent.example.com",
            "sender": "spoof@example.org",
            "subject": "Unverified",
            "text_body": "No auth",
            "message_id": "<evt-unverified-1@example.org>",
            "spf_result": "fail",
            "dkim_result": "pass",
        },
    )
    assert unverified.status_code == 200
    assert len(calls) == 2
    assert calls[1]["body"]["sender_verified"] is False
    assert calls[1]["body"]["provider"] == "email"
    assert calls[1]["body"]["recipient"] == "alpha@agent.example.com"
    assert calls[1]["body"]["sender_domain"] == "example.org"


def test_ingest_event_webhook_failure_does_not_drop_persisted_email(tmp_path: Path, monkeypatch) -> None:
    def fake_urlopen(req, timeout=5):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    settings = Settings(
        app_env="test",
        database_path=str(tmp_path / "fail_event_inbox.sqlite3"),
        webhook_secret="test-webhook-secret",
        admin_password="test-admin-password-123",
        session_secret="test-session-secret-0123456789abcdef",
        allowed_domain="agent.example.com",
        event_webhook_url="http://127.0.0.1:8787/events",
        event_webhook_secret="ovue-secret-123",
    )
    client = TestClient(create_app(settings))
    admin_hdr = {"X-Admin-Token": "test-admin-password-123"}

    agent_resp = client.post("/api/admin/agents", headers=admin_hdr, json={"mailbox": "alpha"})
    assert agent_resp.status_code == 200
    token = agent_resp.json()["token"]

    ingest_resp = client.post(
        "/api/ingest",
        headers={"X-Webhook-Secret": "test-webhook-secret"},
        json={
            "recipient": "alpha@agent.example.com",
            "sender": "alerts@example.com",
            "subject": "Downstream down",
            "text_body": "Must still persist",
            "message_id": "<evt-fail-1@example.com>",
        },
    )
    assert ingest_resp.status_code == 200
    assert ingest_resp.json()["status"] == "stored"

    inbox_resp = client.get("/api/messages", headers={"Authorization": f"Bearer {token}"})
    assert inbox_resp.status_code == 200
    messages = inbox_resp.json()["messages"]
    assert len(messages) == 1
    assert messages[0]["subject"] == "Downstream down"
