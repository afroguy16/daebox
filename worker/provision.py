#!/usr/bin/env python3
"""
Code-first Cloudflare Email Routing provisioner for agent.example.com.
Requires:
  CLOUDFLARE_API_TOKEN (Zone:Email Routing Rules:Edit + Workers Scripts:Edit)
  CLOUDFLARE_ZONE_ID   (Zone ID for example.com)
  AGENT_MAILBOXES      (Comma-separated list, e.g. "akpan,timi,titi,eghwo,okon")
  WORKER_NAME          (Default: "agent-inbox-router")
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


def cf_api(token: str, method: str, path: str, body: dict | None = None) -> dict:
    url = f"https://api.cloudflare.com/client/v4{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Cloudflare API {method} {path} -> {exc.code}: {exc.read().decode('utf-8', errors='replace')}") from exc


def main() -> int:
    token = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
    zone_id = os.getenv("CLOUDFLARE_ZONE_ID", "").strip()
    worker_name = os.getenv("WORKER_NAME", "agent-inbox-router").strip()
    domain = os.getenv("AGENT_DOMAIN", "agent.example.com").strip()
    mailboxes = [m.strip().lower() for m in os.getenv("AGENT_MAILBOXES", "akpan,timi,titi,eghwo,okon").split(",") if m.strip()]

    if not token or not zone_id:
        print("Set CLOUDFLARE_API_TOKEN and CLOUDFLARE_ZONE_ID", file=sys.stderr)
        return 2

    # Fetch existing Email Routing rules
    existing = cf_api(token, "GET", f"/zones/{zone_id}/email/routing/rules?per_page=100").get("result", [])
    existing_addrs = set()
    for rule in existing:
        for matcher in rule.get("matchers", []):
            if matcher.get("field") == "to" and matcher.get("value"):
                existing_addrs.add(matcher["value"].lower())

    created = []
    skipped = []
    for box in mailboxes:
        addr = f"{box}@{domain}".lower()
        if addr in existing_addrs:
            skipped.append(addr)
            continue
        payload = {
            "name": f"Agent Inbox: {box}",
            "enabled": True,
            "matchers": [{"type": "literal", "field": "to", "value": addr}],
            "actions": [{"type": "worker", "value": [worker_name]}],
        }
        cf_api(token, "POST", f"/zones/{zone_id}/email/routing/rules", payload)
        created.append(addr)

    print(json.dumps({"status": "ok", "worker": worker_name, "created": created, "skipped": skipped}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
