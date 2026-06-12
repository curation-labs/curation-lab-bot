# Deployment Notes — Hermes + Hetzner

This is the runbook + post-mortem for getting **two Hermes-based Slack bots** (CurationBot
and PRReviewer) running on a single Hetzner Cloud box. Everything here is grounded in what
we actually hit during the first deploy on 2026-06-11 / 2026-06-12, including the things
that broke.

If you're a teammate inheriting this, read this top-to-bottom once. The "Footguns" section
is the part future-you will thank you for.

## What's deployed

| Bot | Profile | Slack identity | Model | What it does |
| --- | --- | --- | --- | --- |
| **CurationBot** | `default` | `@curationlabbot` | `moonshotai/kimi-k2-0905` | Answers questions about the Curation Labs Notion workspace via GBrain |
| **PRReviewer** | `pr-reviewer` | `@prreviewer` | `anthropic/claude-haiku-4.5` | Reviews GitHub PRs from `curation-labs/*`. Manual `@-mention` works; auto-trigger on PR opened in `#dev-github` is wired up |

Both run on the same box: **Hetzner Cloud CPX22 in Falkenstein** (`167.233.122.38`),
Ubuntu 24.04, 2 vCPU x86, 4 GB RAM, ~€5.68/mo.

Each bot is a Hermes "profile" with its own SOUL.md, config.yaml, .env, skills, sessions,
and home directory. They run as separate `systemd --user` services and can be started,
stopped, and updated independently.

## Architecture

```
                  ┌──────────────────────────────────────────────┐
                  │ Hetzner CPX22  (167.233.122.38, Ubuntu 24.04) │
                  ├──────────────────────────────────────────────┤
                  │                                              │
   Notion API  →  │  notion-to-gbrain.mjs  →  GBrain (PGLite)    │
                  │                              │               │
                  │  hermes-gateway.service ◄────┘ MCP (stdio)   │
                  │       (default / CurationBot)                │
                  │                                              │
                  │  hermes-gateway-pr-reviewer.service          │
                  │       (PRReviewer, uses gh CLI)              │
                  │                                              │
                  └─────┬────────────────────────────────────────┘
                        │
                        │ Slack Socket Mode (1 app per bot)
                        ▼
                  Curation Labs Slack workspace
```

Both bots talk to **OpenRouter** for LLM inference (Kimi K2 for CurationBot, Claude Haiku
4.5 for PRReviewer). OpenRouter cost so far is pennies because traffic is light.

## One-time setup

### 1. Provision the server

`hcloud` CLI is the fastest path (the web console works too, but more clicking):

```bash
# Mac install (no Homebrew? grab the prebuilt darwin-arm64 tarball from
# https://github.com/hetznercloud/cli/releases/latest)
brew install hcloud

# Auth once (token from https://console.hetzner.cloud → project → Security → API Tokens)
HCLOUD_TOKEN=<token> hcloud context create curation-lab --token-from-env

# Upload SSH key
hcloud ssh-key create --name jgbae-mac --public-key-from-file ~/.ssh/id_ed25519.pub

# Provision (CPX22 is the right tier; the older "CX22" line was retired)
hcloud server create --name curation-bot --type cpx22 --image ubuntu-24.04 \
  --location fsn1 --ssh-key jgbae-mac
```

Returns the IPv4. SSH availability takes ~30-60s after the create call returns.

### 2. Bootstrap with deploy.sh

```bash
./deploy.sh <ip>
```

Heads up — `deploy.sh` is **not idempotent and has a fragile failure mode**: if
`bun install` fails (it does, because the base image is missing `unzip`), `set -e`
aborts the whole script silently and the rest of the setup (Node install via apt,
scp'ing config files, mkdir-ing `~/curation-lab-bot`, copying the ingest scripts) is
skipped. See `Footguns → deploy.sh fragility` for the manual recovery commands.

The minimal set of things deploy.sh is *supposed* to leave on the box:

| Path | Purpose |
| --- | --- |
| `/usr/local/bin/hermes` | Hermes runtime (v0.16.0+) |
| `~/.bun/bin/bun`, `~/.bun/bin/gbrain` | Bun + GBrain CLI |
| `/usr/local/bin/node` | Node 22 (for the Notion ingest script) |
| `~/.hermes/config.yaml` | CurationBot config |
| `~/.hermes/SOUL.md` | CurationBot persona |
| `~/.hermes/skills/curationbot-citations/SKILL.md` | Citation format skill |
| `~/curation-lab-bot/notion-to-gbrain.mjs`, `run-ingest.sh` | Notion ingest |

### 3. Fill in API keys

Two env files, mode 600, on the server:

```bash
# ~/.hermes/.env  — used by the CurationBot gateway
OPENROUTER_API_KEY=sk-or-v1-...
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
SLACK_ALLOWED_USERS=U...
SLACK_HOME_CHANNEL=D...

# ~/.apikeys/.env  — used by the Notion ingest script
NOTION_API_KEY=ntn_...
OPENAI_API_KEY=sk-...   # for text-embedding-3-small
VOYAGE_API_KEY=         # optional, not used by default
```

Per-profile env (PRReviewer) lives at `~/.hermes/profiles/pr-reviewer/.env`.

### 4. Initialize GBrain + first Notion ingest

```bash
# On the server, in any shell with ~/.apikeys/.env loaded
gbrain init --pglite --embedding-model openai:text-embedding-3-small

# Stop the gateway first — PGLite is single-writer; the gateway holds the lock.
# (See Footguns → PGLite contention.)
hermes gateway stop

# Then ingest
cd ~/curation-lab-bot && node notion-to-gbrain.mjs
# Or, idempotently: ./run-ingest.sh   (handles gateway stop/start for you)

hermes gateway start
```

A full ~1500-page Notion workspace takes **~2.5 hours to export** + ~10–15 min to embed.
Plan accordingly.

### 5. Install + start the gateway

```bash
hermes gateway install   # creates ~/.config/systemd/user/hermes-gateway.service
hermes gateway start     # plus systemd linger so it survives logout/reboot
```

DM `@curationlabbot` in Slack — bot should reply with a startup notification.

### 6. (Optional) Add a second bot via a new profile

```bash
hermes profile create pr-reviewer --description "Reviews GitHub PRs"

# Write SOUL.md + config.yaml + .env into ~/.hermes/profiles/pr-reviewer/
# Then auth gh inside the profile's home dir (NOT /root):
mkdir -p ~/.hermes/profiles/pr-reviewer/home/.config/gh
HOME=~/.hermes/profiles/pr-reviewer/home gh auth login --with-token < <(grep ^GITHUB_TOKEN= ~/.hermes/profiles/pr-reviewer/.env | cut -d= -f2-)

# Wrapper command (added to ~/.local/bin/ automatically)
pr-reviewer gateway install
pr-reviewer gateway start
```

Each profile gets its own `hermes-gateway-<name>.service` unit.

## Operating playbook

### Check status

```bash
systemctl --user list-units --type=service | grep hermes
hermes gateway status            # for default profile
pr-reviewer gateway status       # for the pr-reviewer profile
tail -f ~/.hermes/logs/gateway.log
tail -f ~/.hermes/profiles/pr-reviewer/logs/gateway.log
```

### Restart

```bash
hermes gateway restart           # default
pr-reviewer gateway restart      # pr-reviewer
```

### Update SOUL or config

Edit `~/.hermes/<file>` or `~/.hermes/profiles/<name>/<file>`, then `restart`. Config
changes do **not** hot-reload.

### Re-ingest Notion (nightly cron candidate)

```bash
~/curation-lab-bot/run-ingest.sh
```

`run-ingest.sh` already stops/starts the gateway for the PGLite lock. **The bot is offline
during ingest** — currently ~2.5h for a full re-ingest because there is no incremental
sync. Schedule for off-hours.

### Manage MCP servers

```bash
hermes mcp list
hermes mcp add <name> --command <cmd> --args <args...>
hermes mcp remove <name>
```

GBrain MCP was added via `hermes mcp add gbrain --command /root/.bun/bin/gbrain --args
serve`. It exposes 89 tools; we should trim to ~5 (`search`, `query`, `get_page`,
`list_pages`, `think`) to reduce model attention load. Not yet done.

## Footguns

These are the things that broke. Every entry is a real lesson from this deploy.

### deploy.sh fragility

**Symptom:** Hermes installs fine, but the rest of the script silently skips. SOUL.md
and config.yaml on the server are still the Hermes installer's defaults (`claude-opus-4.6`,
generic persona), and `~/curation-lab-bot/` doesn't exist.

**Cause:** `set -e` + `apt install -y` not finding `ripgrep`/`ffmpeg` (snap-only on
24.04) + `bun install` failing because `unzip` isn't pre-installed. First failing step
aborts everything after.

**Fix (manual, while deploy.sh is unfixed):**
```bash
ssh root@<ip> 'apt-get install -y unzip && curl -fsSL https://bun.sh/install | bash'
ssh root@<ip> '~/.bun/bin/bun install -g github:garrytan/gbrain'
ssh root@<ip> 'mkdir -p ~/curation-lab-bot ~/.hermes/skills/curationbot-citations'
scp config/hermes-config.yaml root@<ip>:~/.hermes/config.yaml
scp config/SOUL.md root@<ip>:~/.hermes/SOUL.md
scp config/skills/curationbot-citations/SKILL.md root@<ip>:~/.hermes/skills/curationbot-citations/SKILL.md
scp notion-to-gbrain.mjs run-ingest.sh root@<ip>:~/curation-lab-bot/
```

**Long-term fix:** pre-install `unzip`, drop `set -e` or add `|| true` to the fragile
steps, add explicit `mkdir` before the final scp's.

### PGLite contention

**Symptom:** `gbrain import`, `gbrain stats`, `gbrain search` all return
`GBrain: Timed out waiting for PGLite lock.` Or the Notion ingest's final
`gbrain import` step fails with the same error.

**Cause:** PGLite is single-writer. The Hermes gateway runs `gbrain serve` as an MCP
server, which holds an exclusive PGLite lock. Any second `gbrain` process can't acquire
the lock.

**Fix:** stop the gateway, run the gbrain command, restart the gateway. `run-ingest.sh`
already does this; if you're invoking `gbrain` manually for one-offs, do it yourself:

```bash
hermes gateway stop
gbrain stats
hermes gateway start
```

**Future cleanup:** split `notion-to-gbrain.mjs` into export + import phases so the
gateway only needs to be down for the ~10-15 min import phase, not the ~2.5h export.

### Per-profile HOME isolation breaks `gh` / `git` / `ssh` auth

**Symptom:** The bot's `terminal` tool sees `~/.config/gh/` as nonexistent and `gh auth
status` reports "not authenticated", even though running the same command in a regular
SSH session works perfectly.

**Cause:** Hermes overrides `HOME` in every subprocess to `~/.hermes/profiles/<name>/home/`
for credential isolation between profiles (see
`/usr/local/lib/hermes-agent/tools/environments/local.py:_make_run_env`). The bot's
shells **never see /root/**.

**Fix:** authenticate the tool inside the profile's HOME:

```bash
PROFILE_HOME=~/.hermes/profiles/pr-reviewer/home
mkdir -p $PROFILE_HOME/.config/gh
echo "$GITHUB_TOKEN" | HOME=$PROFILE_HOME gh auth login --with-token
HOME=$PROFILE_HOME gh auth status   # should now say authenticated
```

Same pattern for `git config --global`, SSH keys (`~/.ssh/`), `npm`, etc. Each new
profile needs this re-done.

### Provider env var blocklist

**Symptom:** `WARNING tools.env_passthrough: refusing to register Hermes provider
credential 'GH_TOKEN' from config.yaml (blocked by _HERMES_PROVIDER_ENV_BLOCKLIST; see
GHSA-rhgp-j443-p4rf).`

**Cause:** Hermes hard-blocks certain env vars from being passed to the terminal
subprocess to prevent agents from exfiltrating provider credentials via `echo $GH_TOKEN`.
The blocklist includes `GH_TOKEN`, `GITHUB_TOKEN`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`,
`SLACK_BOT_TOKEN`, etc.

**Fix:** don't try to fight the blocklist. Instead, give the tool its credential through
its own auth file (see the `gh auth login` example above). The blocklist is correct
security posture.

### Kimi K2 + Hermes streaming tool-call corruption

**Symptom:** Bot enters a tool-call loop, agent log shows repeated
`WARNING agent.message_sanitization: Unrepairable tool_call arguments for execute_code
— replaced with empty object (was: "{\"code\":\"import requests\\n...")`. Bot
eventually gives up and asks the user to run commands manually.

**Cause:** Kimi K2 streams tool-call JSON in chunks via OpenRouter, and Hermes's
streaming handler closes the stream before the arguments are fully assembled. The
arguments arrive as truncated JSON and get sanitized to `{}`. The tool runs with no
args, fails, model retries, same bug, infinite loop.

**Fix for tool-using bots:** switch to `anthropic/claude-haiku-4.5`. PRReviewer was
moved to Haiku for this reason. Cost difference: ~$0.05/review (Haiku) vs ~$0.03/review
(Kimi). Worth it.

**Fix for Q&A bots:** Kimi is fine for chat without tools or with single-call tool
patterns (which is most of what CurationBot needs — search GBrain, return result).
If CurationBot ever shows the same loop behavior, swap it too.

### Slack: "Sending messages to this app has been turned off"

**Symptom:** The DM with the bot has no message input field.

**Cause:** Slack default for new apps is to disable the messages tab composer.

**Fix:** api.slack.com/apps → app → App Home → check
"Allow users to send Slash commands and messages from the messages tab".

### Slack: bot doesn't see GitHub-app messages

**Symptom:** Auto-trigger doesn't fire when the GitHub Slack app posts in
`#dev-github`.

**Cause:** Hermes' default `slack.allow_bots: "none"` silently drops messages from
other bots to prevent bot-to-bot echo loops.

**Fix:** in the channel-listening profile (PRReviewer), set:

```yaml
slack:
  allow_bots: all                          # see other bots
  free_response_channels: C069SE7GHPB      # # dev-github
  reply_in_thread: true
  channel_prompts:
    C069SE7GHPB: |
      [tight filter prompt — silent unless message is a PR-opened event]
```

Plus add `channels:history` scope, subscribe to `message.channels`, reinstall the
Slack app, and `/invite @prreviewer` to the channel.

### OpenAI "insufficient_quota" with a valid key

**Symptom:** Every `text-embedding-3-small` call fails with
`"error":"insufficient_quota"`, but `GET /v1/models` returns the model list
(so the key authenticates).

**Cause:** OpenAI's "insufficient_quota" means the account/project has $0 spendable
balance, not that the key is invalid. Service-account keys (`sk-svcacct-…`) are
project-scoped and each project can have its own budget cap.

**Fix:** platform.openai.com/settings/organization/billing/overview → add credit;
also platform.openai.com/settings/organization/projects → click project → Limits →
confirm monthly budget isn't $0.

### GitHub fine-grained PAT needs explicit "Pull requests" permission

**Symptom:** `gh pr list` returns `GraphQL: Resource not accessible by personal access
token (repository.pullRequests)`. Same token can list repos, read contents, etc.

**Cause:** Fine-grained PATs split repo permissions per-scope. "Contents: Read" doesn't
imply PR access; you need "Pull requests: Read" (or "Read and write" if the bot will
post review comments back to PRs).

**Fix:** github.com/settings/personal-access-tokens → token → Repository permissions →
Pull requests → Read and write → Update. No need to re-issue the token; the existing
one gains the new permission immediately.

## Costs

Verified actuals after ~2 days of running:

| Line item | Cost | Note |
| --- | --- | --- |
| Hetzner CPX22 + IPv4 | **~€5.68/mo** | Hourly-billed. ~€0.008/h if you destroy and recreate often. |
| OpenAI `text-embedding-3-small` | **~$0.10/full ingest** | 1577 pages × ~3K tokens × $0.02/M. Re-ingest costs the same — no incremental sync. |
| OpenRouter Kimi K2 0905 | **~$0.03/Slack query** | CurationBot Q&A. Input $0.60/M, output $2.50/M. |
| OpenRouter Claude Haiku 4.5 | **~$0.05/PR review** | PRReviewer. Input $1/M, output $5/M. |
| Notion + GitHub API | **$0** | Free tiers cover us comfortably. |
| **Realistic monthly total** | **~€7–10/mo** | At light usage. PR auto-review in `#dev-github` is the main variable cost — 50 PRs/day at ~$0.05 each is ~$75/mo extra. |

## Known gaps / next steps

- **CurationBot is offline** as of this write-up because the OpenAI project is at $0
  quota and the full Notion ingest hasn't completed. Resume with
  `gbrain import ~/curation-lab-bot/notion-export/` (markdown files are preserved
  there) once billing is fixed, then `hermes gateway start`.
- **GBrain has 89 MCP tools enabled** in CurationBot's config. Trim to ~5 needed.
- **`notion-to-gbrain.mjs` does no incremental sync.** It re-fetches every Notion page
  on every run and rebuilds GBrain from scratch. Notion's `last_edited_time` is
  already captured in frontmatter — incremental is straightforward to add.
- **Block-type coverage in the Notion ingest is partial:** images, embeds, tables,
  equations, synced blocks, child databases, and column layouts are silently dropped.
- **`deploy.sh` should pre-install `unzip` and drop `set -e`** so failures of optional
  steps don't abort the whole bootstrap.
- **`run-ingest.sh` takes the bot offline for the entire ingest (~2.5h).** Splitting
  the ingest into export + import phases would limit downtime to ~15 min.
- **PRReviewer's Slack manifest is missing `groups:read`.** Adds a recurring 5-min
  warning to the log and prevents the bot from operating in private channels. Add it
  if you want either of those.

## Reference

- **Hetzner Cloud Console:** https://console.hetzner.cloud/
- **OpenRouter dashboard:** https://openrouter.ai/activity
- **Hermes docs:** https://hermes-agent.nousresearch.com/
- **GBrain repo:** https://github.com/garrytan/gbrain
- **Server SSH:** `ssh root@167.233.122.38`
- **Profile dirs:** `~/.hermes/profiles/<name>/`
- **Markdown export backup (in case `/tmp` gets wiped):** `~/curation-lab-bot/notion-export/`
