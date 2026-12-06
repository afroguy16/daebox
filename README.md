# daebox

Self-hosted per-agent email inbox service and Cloudflare Email Worker. Receives inbound mail over an authenticated webhook, extracts OTP codes and HTTPS links, and gives each agent a scoped, read-only mailbox API alongside a minimal operator web UI. See [DEPLOY.md](DEPLOY.md) for deployment and configuration details.

## CLI

Install the zero-dependency `daebox` CLI (see [tools/README.md](tools/README.md) for all actions, flags, and environment variables):

```sh
uv tool install git+https://github.com/afroguy16/daebox.git#subdirectory=tools
# or: pipx install git+https://github.com/afroguy16/daebox.git#subdirectory=tools
```

Or paste the agent skill URL into an agent prompt for automatic setup:

`https://raw.githubusercontent.com/afroguy16/daebox/main/skills/daebox-cli/SKILL.md`

Quick example:

```sh
export DAEBOX_URL=https://your-daebox-host
export DAEBOX_TOKEN=agbox_...

daebox list
daebox latest --unread-only --consume
daebox wait --from github.com --timeout 60 --consume
```

## 1. Contributions

1.1 This repository is offered as it is. There is no support and no promise of replies.

1.2 Issues are switched off, and pull requests from outside are not accepted. Fork it and adapt it to your own projects.

1.3 To report a security problem, follow the steps on the security page, not an issue or a pull request.

## 2. Licence

Licensed under the MIT licence (see LICENSE).
