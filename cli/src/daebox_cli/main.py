#!/usr/bin/env python3
"""
Registered Tool-First client for Daebox.
Encapsulates the agent's scoped token (from AGENT_INBOX_TOKEN or AGENT_INBOX_TOKEN_FILE)
and outputs deterministic JSON stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def _load_token() -> str:
    for env_key in ("DAEBOX_TOKEN", "AGENT_INBOX_TOKEN"):
        env_tok = os.getenv(env_key, "").strip()
        if env_tok:
            return env_tok
    for file_key in ("DAEBOX_TOKEN_FILE", "AGENT_INBOX_TOKEN_FILE"):
        tok_file = os.getenv(file_key, "").strip()
        if tok_file:
            return Path(tok_file).read_text(encoding="utf-8").strip()
    raise RuntimeError("Set DAEBOX_TOKEN / DAEBOX_TOKEN_FILE (or AGENT_INBOX_TOKEN / AGENT_INBOX_TOKEN_FILE)")


def _call(base_url: str, path: str, params: dict | None = None, method: str = "GET") -> dict:
    token = _load_token()
    qs = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in (None, "")})
    url = f"{base_url.rstrip('/')}{path}" + (f"?{qs}" if qs else "")
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "agent-inbox-tool/0.2",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return {"status": "error", "http_status": exc.code, "error": detail}


def _wait_for_message(args: argparse.Namespace) -> dict:
    deadline = time.monotonic() + max(1, args.timeout)
    params = {
        "alias": args.alias,
        "q": args.query,
        "sender": args.sender,
        "unread_only": "true" if args.unread_only else "",
        "since": str(args.since) if args.since is not None else "",
    }
    while True:
        out = _call(args.url, "/api/messages/latest", params)
        if out.get("status") != "error":
            if args.consume and out.get("message", {}).get("id") is not None:
                _call(args.url, f"/api/messages/{out['message']['id']}/consume", method="POST")
            return out
        if out.get("http_status") != 404:
            return out
        if time.monotonic() >= deadline:
            return {"status": "timeout", "error": f"No matching message arrived within {args.timeout}s"}
        time.sleep(min(max(0.5, args.poll_interval), 5.0))


def main() -> int:
    parser = argparse.ArgumentParser(prog="daebox", description="Read scoped Daebox mailbox")
    parser.add_argument("action", choices=["list", "latest", "wait", "consume"])
    parser.add_argument(
        "--url",
        default=os.getenv("DAEBOX_URL") or os.getenv("AGENT_INBOX_URL", "https://inbox.example.com"),
    )
    parser.add_argument("--alias", default="")
    parser.add_argument("--from", dest="sender", default="", help="Filter by sender email or domain")
    parser.add_argument("--query", default="")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--unread-only", action="store_true")
    parser.add_argument("--consume", action="store_true")
    parser.add_argument("--since", type=float, default=None)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--poll-interval", type=float, default=2.0)
    parser.add_argument("--id", type=int, default=None, help="Message ID for consume")
    args = parser.parse_args()

    try:
        if args.action == "wait":
            out = _wait_for_message(args)
        elif args.action == "consume":
            if args.id is None:
                raise ValueError("--id is required for consume")
            out = _call(args.url, f"/api/messages/{args.id}/consume", method="POST")
        elif args.action == "latest":
            out = _call(
                args.url,
                "/api/messages/latest",
                {
                    "alias": args.alias,
                    "q": args.query,
                    "sender": args.sender,
                    "unread_only": "true" if args.unread_only else "",
                    "since": str(args.since) if args.since is not None else "",
                },
            )
            if args.consume and out.get("status") != "error" and out.get("message", {}).get("id") is not None:
                _call(args.url, f"/api/messages/{out['message']['id']}/consume", method="POST")
        else:
            out = _call(
                args.url,
                "/api/messages",
                {
                    "alias": args.alias,
                    "q": args.query,
                    "sender": args.sender,
                    "limit": args.limit,
                    "unread_only": "true" if args.unread_only else "",
                },
            )
        print(json.dumps(out))
        return 0 if out.get("status") not in ("error", "timeout") else 1
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
