# Agent Inbox Deployment Handoff

`agent-inbox` provides isolated per-agent email inboxes for `@agent.example.com` (with `+` alias support, OTP/link extraction, and an Admin UI).

## Build context and Dockerfile

| Service | Build context | Dockerfile | Internal port |
| --- | --- | --- | ---: |
| `agent-inbox` | `studio/apps/agent-inbox` | `Dockerfile` | `8000` |

Bind `0.0.0.0:8000` inside `sandbox_net` with no host port mappings.

## Caddy routing

Route `inbox.example.com` (or chosen domain) to `agent-inbox:8000`.

## Environment variables

Configured via `/path/to/secrets/agent-inbox.env` (never committed):

- `APP_ENV` (`production`)
- `DATABASE_PATH` (`/data/agent_inbox.sqlite3`)
- `INBOX_ALLOWED_DOMAIN` (`agent.example.com`)
- `INBOX_WEBHOOK_SECRET`
- `INBOX_ADMIN_PASSWORD`
- `INBOX_SESSION_SECRET`

## Persistent data

Mount Docker volume `agent_inbox_data` at `/data` (`10001:10001`).
