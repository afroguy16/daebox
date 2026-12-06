# Daebox CLI (`daebox`)

Zero-dependency Python CLI for reading and waiting on a scoped Daebox mailbox. Designed for both developers and autonomous agents.

## 1. Installation

### 1.1 Manual install

Install globally with `uv` or `pipx`:

```sh
uv tool install git+https://github.com/afroguy16/daebox.git#subdirectory=cli
```

Or with `pipx`:

```sh
pipx install git+https://github.com/afroguy16/daebox.git#subdirectory=cli
```

Requires Python 3.10+. No third-party runtime dependencies are needed.

### 1.2 Automatic setup using the Daebox CLI skill

Paste this Skill URL into your agent prompt:

`https://raw.githubusercontent.com/afroguy16/daebox/main/agents/skills/daebox-cli/SKILL.md`

## 2. Configuration

Set the base URL of your Daebox server and your scoped mailbox Bearer token:

| Variable | Description |
|---|---|
| `DAEBOX_URL` | Base URL of the Daebox server (fallback: `AGENT_INBOX_URL`) |
| `DAEBOX_TOKEN` | Scoped agent Bearer token, e.g. `agbox_...` (fallback: `AGENT_INBOX_TOKEN`) |
| `DAEBOX_TOKEN_FILE` | Path to a file containing the token, used if `DAEBOX_TOKEN` is unset (fallback: `AGENT_INBOX_TOKEN_FILE`) |

## 3. Actions

```text
daebox <action> [options]
```

- **`list`** — List messages in your mailbox (newest first).
- **`latest`** — Fetch the single most recent matching message (`404` if none).
- **`wait`** — Poll `/api/messages/latest` until a matching message arrives or `--timeout` expires.
- **`consume`** — Mark a specific message as read/consumed (`POST /api/messages/<id>/consume`, requires `--id`).

## 4. Options

| Flag | Applies to | Description | Default |
|---|---|---|---|
| `--url <url>` | All | Daebox server base URL | `$DAEBOX_URL` |
| `--alias <addr>` | `list`, `latest`, `wait` | Filter by exact `+alias` recipient address | `""` |
| `--from <sender>` | `list`, `latest`, `wait` | Substring filter on sender address or domain | `""` |
| `--query <text>` | `list`, `latest`, `wait` | Substring search across subject, sender, and body | `""` |
| `--limit <n>` | `list` | Maximum number of messages to return | `10` |
| `--unread-only` | `list`, `latest`, `wait` | Only return unconsumed messages | `false` |
| `--consume` | `latest`, `wait` | Automatically mark the returned message as consumed | `false` |
| `--since <epoch>` | `latest`, `wait` | Only match messages received after this Unix timestamp | `None` |
| `--timeout <sec>` | `wait` | Maximum seconds to wait before timing out | `60` |
| `--poll-interval <sec>` | `wait` | Seconds between polls (clamped to `0.5`–`5.0`) | `2.0` |
| `--id <msg_id>` | `consume` | Message ID to mark as consumed (required for `consume`) | `None` |

## 5. Output & Exit Codes

Every command prints a single JSON object to `stdout`:
- Exit code `0`: request succeeded (for `latest`/`wait`, includes `message.otps` and `message.links`).
- Exit code `1`: HTTP/config error (`{"status": "error", ...}`) or wait timeout (`{"status": "timeout", ...}`).

## 6. Examples

```sh
# List the 5 most recent unread messages
daebox list --unread-only --limit 5

# Wait up to 90s for a GitHub verification email and mark it consumed
daebox wait --from github.com --unread-only --timeout 90 --consume

# Check the latest message sent to a specific +alias
daebox latest --alias "akpan+gh@agent.example.com"

# Mark a message ID as consumed manually
daebox consume --id 42
```
