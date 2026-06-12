# curation-lab-bot — Repo Knowledge

_Last updated: 2026-06-12_

> 📘 **For the full deployment runbook, footguns, costs, and operating playbook,
> read [`DEPLOYMENT.md`](../../DEPLOYMENT.md) at the repo root.** This file is the
> shorter agent-facing summary.

## What this is

`curation-lab-bot` is the deployment + ingestion harness for **two Slack bots** that run
on a single Hetzner box as separate Hermes profiles:

1. **CurationBot** (`@curationlabbot`, default profile) — answers questions about the
   Curation Labs Notion workspace using a GBrain-indexed copy of every page.
2. **PRReviewer** (`@prreviewer`, `pr-reviewer` profile) — reviews GitHub PRs from
   `curation-labs/*` repos. Triggers manually via @-mention; also wired to auto-review
   PRs posted by the GitHub Slack app in `#dev-github`.

Neither bot's runtime is in this repo — they live on the server. This repo contains the
ingestion pipeline, the CurationBot config + SOUL + skills, and the one-shot deploy
script.

## Architecture

```
Notion workspace
    │  (notion-to-gbrain.mjs, run nightly via cron-style run-ingest.sh)
    ▼
GBrain (local vector store, PGlite + OpenAI text-embedding-3-small)
    │  (queried via GBrain tools exposed to Hermes)
    ▼
Hermes agent runtime  ── OpenRouter ──► anthropic/claude-3.5-haiku
    │
    ▼
Slack (mention-triggered, replies in-channel)
```

## Current model

**`moonshotai/kimi-k2-0905`** via **OpenRouter**, configured in
[config/hermes-config.yaml](config/hermes-config.yaml):

```yaml
model:
  default: moonshotai/kimi-k2-0905
  max_tokens: 4096
  provider: openrouter
  base_url: https://openrouter.ai/api/v1
```

Switched from `anthropic/claude-3.5-haiku` on 2026-06-11. Other Kimi variants on OpenRouter
if we want to swap: `moonshotai/kimi-k2` (unpinned latest), `moonshotai/kimi-k2-thinking`
(reasoning trace; slower, better synthesis), or `moonshotai/kimi-k2:free` (free tier, rate-limited).

## Repo layout

| Path | Purpose |
| --- | --- |
| [notion-to-gbrain.mjs](notion-to-gbrain.mjs) | Node script. Walks every Notion page via the search API, converts blocks → Markdown with frontmatter (`notion_id`, `notion_url`, timestamps), writes to a temp dir, then runs `gbrain import` on it. Handles 429s with exponential backoff. |
| [run-ingest.sh](run-ingest.sh) | Wrapper that loads keys from `~/.apikeys/.env` and runs the ingestion. Designed to be invoked by cron, logs to `/tmp/notion-ingest.log`. |
| [deploy.sh](deploy.sh) | One-shot SSH bootstrapper for a fresh Ubuntu 24.04 server. Installs Hermes, Bun, GBrain (`github:garrytan/gbrain`), Node 22. Copies config + scripts. |
| [config/hermes-config.yaml](config/hermes-config.yaml) | Hermes runtime config — model, Slack behavior (`require_mention: true`, `reply_in_thread: false`), display settings. Lands at `~/.hermes/config.yaml`. |
| [config/SOUL.md](config/SOUL.md) | Bot persona / system prompt. Defines CurationBot's voice, search-then-cite behavior, "always surface 2–3 related pages", "minimum 3–5 sentence synthesis". |
| [config/skills/curationbot-citations/SKILL.md](config/skills/curationbot-citations/SKILL.md) | Hermes skill (always-active) enforcing Slack-hyperlink citation format `<url\|Page Title>` and a "Related pages" footer block. |
| [.env.example](.env.example) | Two env scopes: `~/.hermes/.env` (Slack tokens, OpenRouter key, allowed users) and `~/.apikeys/.env` (Notion, OpenAI, Voyage keys for ingestion). |

## Key external dependencies

- **Hermes** — agent runtime from Nous Research. Installed via `curl ... | bash`. Runs as
  a Slack gateway (`hermes gateway install && hermes gateway start`).
- **GBrain** — local-first knowledge base by garrytan. Installed via
  `bun install -g github:garrytan/gbrain`. Initialized with
  `gbrain init --pglite --embedding-model openai:text-embedding-3-small`.
- **OpenRouter** — LLM gateway. The bot does not talk to Anthropic directly.
- **Notion API** — version `2022-06-28`. Read-only via `/search` + `/blocks/{id}/children`.

## How the ingestion script behaves

- Fetches **all** workspace pages (paginated, 100 per call).
- For each page: sleeps 300 ms (rate-limit headroom), recursively walks blocks, emits
  Markdown for paragraphs, headings, lists, todos, toggles, code, quotes, callouts,
  dividers, child-page stubs. **Skips** child databases and unknown block types.
- Output filename: `{slug}-{first-8-chars-of-page-id}.md`.
- Output dir: `$TMPDIR/notion-gbrain-export` (wiped on each run).
- After export, shells out to `gbrain import "<dir>"`. No partial-update / incremental sync —
  it's a full re-ingest every run.

## Current state (git)

- Branch: `main`, clean, in sync with `origin/main`.
- Single commit: `bcfe521 feat: curation-lab-bot — Hermes + GBrain + Notion Slack bot`.
- No CI, no tests, no `package.json` (the `.mjs` script runs on the system Node 22 with
  zero npm dependencies — only `fetch` + Node built-ins).

## Behavior contract (from SOUL + skill)

When a user @-mentions the bot in Slack:

1. Search GBrain for the question.
2. Write a synthesized answer of **at least 3–5 sentences** — never just a list of titles.
3. **Cite every Notion page** as a Slack hyperlink `<notion_url|Page Title>` (the
   `notion_url` comes from the frontmatter the ingest script wrote).
4. End with a `*Related pages:*` bullet list of 2–3 extras the user didn't ask for.
5. If nothing relevant is found: say so, suggest who on the team might know. Never fabricate.
6. Use Slack markdown (`*bold*`, `_italic_`, `` `code` ``).

## Production deployment (as of 2026-06-11)

- **Hetzner CPX22 in fsn1**: `167.233.122.38` (Ubuntu 24.04, 2 vCPU, 4 GB, ~€5.68/mo)
- **Hermes v0.16.0** runs as a user-level systemd service: `hermes-gateway.service`
  (linger enabled, survives SSH logout)
- **GBrain v0.42.40.0** stores embeddings in **PGlite** at `~/.gbrain/` (single-writer DB)
- **GBrain wired into Hermes via MCP**: `hermes mcp add gbrain --command /root/.bun/bin/gbrain --args serve`
  exposes all 89 GBrain tools. Lives in `~/.hermes/config.yaml` under `mcp_servers.gbrain`.
- **Slack app**: `@curationlabbot` in workspace **Curation Labs** (team `T066ZL3DENN`),
  Socket Mode, DM-only via home channel `D0B99HZSNN9`

## ⚠️ Known gotcha: PGLite single-writer + gateway holds the lock

The Hermes gateway spawns `gbrain serve` (the MCP server) which holds an exclusive
PGLite write lock. **Any second `gbrain` process — including `gbrain import`, `gbrain
stats`, even `gbrain search` from a shell — gets "Timed out waiting for PGLite lock" and
dies.**

Implication: `gbrain import` (called by `notion-to-gbrain.mjs` at the end of every
ingest) **only succeeds when the Hermes gateway is stopped.** `run-ingest.sh` wraps the
whole ingest with `hermes gateway stop` / `hermes gateway start` for this reason — the
bot is offline for the entire ingest duration (~30-90 min depending on workspace size).

For lower downtime: split `notion-to-gbrain.mjs` so the export phase runs with the
gateway up (no DB writes) and only `gbrain import` runs with it down (~10-15 min).
Not done yet.

## Known gaps / things to be aware of

- **PGLite contention** (see above) — the biggest operational footgun.
- **Full re-ingest each run** — no diff/incremental sync. Fine for a small workspace, will
  hurt as Notion grows. Notion's `last_edited_time` is already captured in frontmatter, so
  incremental is feasible.
- **Block-type coverage is partial** — images, embeds, tables, equations, synced blocks,
  child databases, and column layouts are silently dropped. If users ask about content in
  these blocks, the bot won't find it.
- **No retry around the final `gbrain import`** — if it fails, the script prints the dir
  path and exits 0-ish. Cron won't know.
- **89 GBrain MCP tools exposed** — overkill for a Slack Q&A bot. Trim to ~5 (`search`,
  `query`, `get_page`, `list_pages`, `think`) to keep the model's tool-selection context
  manageable.
- **Secrets split across two files** (`~/.hermes/.env` vs `~/.apikeys/.env`) — easy to
  mis-place a key during onboarding.
- **`deploy.sh` is fragile** — `set -e` + missing `unzip` on a fresh Ubuntu caused the bun
  install to fail silently, which aborted the rest of the script (no scripts copied, no
  skill mkdir, no env scaffolding). Should pre-install `unzip` and remove `set -e` or add
  per-step `|| true` for the fragile install steps.
- **No deploy idempotency** — `deploy.sh` re-runs the installers every time; safe but slow.

## Useful commands

```bash
# Local: dry-run the ingest (needs NOTION_API_KEY exported)
node notion-to-gbrain.mjs

# Server: full deploy from scratch
./deploy.sh <server-ip>

# Server: re-run ingest, log to /tmp
./run-ingest.sh

# Server: smoke-test GBrain after ingest
gbrain search "curation labs"

# Server: restart the Slack gateway
hermes gateway restart
```
