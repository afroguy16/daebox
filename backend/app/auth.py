"""Authentication helpers: SHA-256 token hashing, webhook secret check, and HMAC admin session cookies."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from typing import Optional

SESSION_COOKIE_NAME = "agent_inbox_session"
SESSION_TTL_SECONDS = 86400 * 7


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_agent_token(mailbox: str) -> str:
    return f"agbox_{mailbox}_{secrets.token_urlsafe(24)}"


def sign_admin_cookie(secret: str, expires_at: Optional[int] = None) -> str:
    exp = expires_at if expires_at is not None else int(time.time()) + SESSION_TTL_SECONDS
    payload = base64.urlsafe_b64encode(f"admin:{exp}".encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_admin_cookie(cookie_value: str, secret: str) -> bool:
    if not cookie_value or "." not in cookie_value:
        return False
    payload, sig = cookie_value.split(".", 1)
    expected = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False
    try:
        padded = payload + "=" * (-len(payload) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        role, exp_str = raw.split(":", 1)
        return role == "admin" and int(exp_str) > int(time.time())
    except Exception:
        return False
