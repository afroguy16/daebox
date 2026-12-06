# Agent Inbox (`@agent.example.com`)

Code-first per-agent email inbox service, registered CLI tool, and Cloudflare Email Worker.

- `backend/`: FastAPI + SQLite WAL inbox service (`POST /api/ingest`, `GET /api/messages*`, Admin UI at `/`).
- `tools/`: `TOOL_FIRST_POLICY.md`-compliant tool (`agent_inbox_tool.py` + `manifest.json`).
- `worker/`: Cloudflare Email Worker (`postal-mime` + `wrangler.toml`) and Cloudflare API rule provisioner (`provision.py`).
