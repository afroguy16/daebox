"""Configuration loaded strictly from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Runtime settings for Daebox."""

    app_env: str
    database_path: str
    webhook_secret: str
    admin_password: str
    session_secret: str
    allowed_domain: str
    provision_webhook_url: str = ""
    provision_webhook_secret: str = ""
    event_webhook_url: str = ""
    event_webhook_secret: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        app_env = os.getenv("APP_ENV", "development").strip().lower()
        database_path = os.getenv("DATABASE_PATH", "/data/agent_inbox.sqlite3").strip()
        webhook_secret = os.getenv("INBOX_WEBHOOK_SECRET", "").strip()
        admin_password = os.getenv("INBOX_ADMIN_PASSWORD", "").strip()
        session_secret = os.getenv("INBOX_SESSION_SECRET", "").strip()
        allowed_domain = os.getenv("INBOX_ALLOWED_DOMAIN", "agent.example.com").strip().lower()
        provision_webhook_url = os.getenv("MAILBOX_PROVISION_WEBHOOK_URL", "").strip()
        provision_webhook_secret = os.getenv("MAILBOX_PROVISION_WEBHOOK_SECRET", "").strip()
        event_webhook_url = os.getenv("EVENT_WEBHOOK_URL", "").strip()
        event_webhook_secret = os.getenv("EVENT_WEBHOOK_SECRET", "").strip()

        if not webhook_secret or not admin_password or not session_secret:
            raise RuntimeError(
                "INBOX_WEBHOOK_SECRET, INBOX_ADMIN_PASSWORD, and INBOX_SESSION_SECRET must be set."
            )
        return cls(
            app_env=app_env,
            database_path=database_path,
            webhook_secret=webhook_secret,
            admin_password=admin_password,
            session_secret=session_secret,
            allowed_domain=allowed_domain,
            provision_webhook_url=provision_webhook_url,
            provision_webhook_secret=provision_webhook_secret,
            event_webhook_url=event_webhook_url,
            event_webhook_secret=event_webhook_secret,
        )
