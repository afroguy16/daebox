---
name: daebox-cli
description: Install, configure, and use the daebox CLI to read, wait for, and consume emails/OTPs from a Daebox mailbox. Use when the user pastes this skill URL or asks to install or use the daebox CLI.
---

# Daebox CLI Skill

Follow these steps to install and use the `daebox` CLI on this machine.

## 1. Install `daebox`

1. Check if `daebox` is already installed (`command -v daebox`).
2. If not installed, install it with `uv` or `pipx` (prefer `uv` if available):
   ```sh
   uv tool install git+https://github.com/afroguy16/daebox.git#subdirectory=tools
   ```
   Or with `pipx`:
   ```sh
   pipx install git+https://github.com/afroguy16/daebox.git#subdirectory=tools
   ```
3. Verify installation with `daebox --help`.

## 2. Configure credentials

1. Ensure the Daebox server URL and scoped mailbox token are available in the environment (do not print or log the raw token):
   - `DAEBOX_URL` (or pass `--url <url>`)
   - `DAEBOX_TOKEN` or `DAEBOX_TOKEN_FILE` (`AGENT_INBOX_URL`, `AGENT_INBOX_TOKEN`, and `AGENT_INBOX_TOKEN_FILE` are also supported as fallbacks)
2. If either the URL or token is missing, ask the user for the Daebox URL and where their scoped token is stored (or to set `DAEBOX_TOKEN` / `DAEBOX_TOKEN_FILE`).

## 3. Verify & use

1. Verify connectivity:
   ```sh
   daebox list --limit 1
   ```
   Expect JSON output on stdout and exit code `0`.
2. Common workflows:
   - **Wait for a new OTP/verification link and consume it:**
     ```sh
     daebox wait --from <sender-domain> --unread-only --timeout 60 --consume
     ```
   - **Read the latest unread message:**
     ```sh
     daebox latest --unread-only
     ```
   - **Filter by `+alias`:**
     ```sh
     daebox latest --alias "<mailbox+tag@domain>"
     ```
   - Read `otps` (array of extracted codes) and `links` (array of HTTPS URLs) from the returned `message` JSON object.
