---
marp: true
theme: default
paginate: true
header: "Hermes Skill Evolution"
footer: "@curationlabbot on Hetzner · 2026-06-13"
style: |
  section { font-size: 26px; }
  table { font-size: 22px; }
  h1 { color: #1f2937; }
  code { background: #f3f4f6; padding: 2px 6px; border-radius: 4px; }
  pre { font-size: 18px; }
  .small { font-size: 18px; }
  .muted { color: #6b7280; }
---

# Hermes agents that improve themselves

## Skills as trainable parameters, observed on a Hetzner box

<br>

`@curationlabbot` · Curation Labs · 2026-06-13

<!--
Speaker notes:
- Open by sending a DM to @curationlabbot in Slack on screen. Wait for an answer.
- "This bot is running on a €5/month Hetzner box. Two profiles: CurationBot and PRReviewer."
- "Today's question: what does it mean to say an agent 'evolves'? And does it actually work?"
- Set up: we'll look at the algorithm, then a real experiment, then the result.
-->

---

# The setup running today

```
       ┌────────────────────────────────────────────┐
       │ Hetzner CPX22 · €5.68/mo · Ubuntu 24.04    │
       ├────────────────────────────────────────────┤
       │                                            │
 Notion → Ingest → GBrain (1528 pages, 5576 chunks) │
       │              │ Ollama embeddings, PGLite   │
       │              │                             │
       │     Hermes ◄─┘ MCP                         │
       │     ├── @curationlabbot  (default profile) │
       │     └── @prreviewer      (pr-reviewer)     │
       │                                            │
       └────────────────────────────────────────────┘
              │ Slack Socket Mode
              ▼
       Curation Labs Slack workspace
```

<!--
- Two bots, one box, one runtime.
- Each profile is a self-contained agent: SOUL.md + skills/ + .env.
- Total cost ~$0.10/month at light usage.
- This is the smallest possible "self-evolving agent" deployment.
-->

---

# The problem: we have software discipline for code

|  | Code | Prompts |
| --- | --- | --- |
| Git history | ✅ | ❌ overwrite |
| Tests + CI | ✅ | ❌ eyeball |
| Atomic deploys + rollback | ✅ | ❌ manual `scp` |
| A/B testing | ✅ | ❌ vibes |
| Cost & latency tracked | ✅ | ❌ pray |

**Most agent frameworks make this worse, not better.** You write a system prompt, you ship it, you maintain it by hand.

<!--
- Today's agents are mostly system-prompt-as-magic-string + a runtime.
- Prompts are critical configuration that controls behavior, but they have none of the lifecycle hygiene we apply to code.
- Hermes's pitch is: change this.
-->

---

# Hermes's claim

> *"Treats your `SKILL.md` files as the trainable parameters of an agent that itself never changes."*
> &mdash; `gbrain skillopt --help`

The runtime is frozen. The **data the agent reads** is what gets optimized:

- `SOUL.md` — persona, behavior rules
- `skills/*/SKILL.md` — reusable behavioral modules
- Tool descriptions — Phase 2 (planned)

Three mechanisms ship today:

| Mechanism | What | When |
| --- | --- | --- |
| `hermes profile update` | Pull from git/registry | Source-controlled bumps |
| `gbrain skillopt` | **On-box optimization** | **Production-shaped tuning** |
| Nous `hermes-agent-self-evolution` | DSPy + GEPA, external | Research-grade |

<!--
- The "skills as trainable parameters" framing is borrowed from ML — and it's exactly the right framing.
- We're going to focus on the middle row, gbrain skillopt, because it's the most production-shaped path.
- Nous's external evolution tool uses GEPA (the academic paper) - we'll compare later.
-->

---

# The SkillOpt algorithm — 6 steps

```
For each step:
  1. Forward pass    — run candidate skill against batch from D_train
  2. Backward pass   — 2 reflect calls (failures + successes) propose edits
  3. Rank + clip     — top-N edits within LR budget (cosine schedule)
  4. Apply           — D9 tagged-result patches (frontmatter forbidden D5)
  5. Validation gate — D12 median-of-3 + epsilon=0.05
  6. Commit          — D8 history-intent-first 5-step atomic write
```

Based on the SkillOpt paper (arXiv 2605.23904, MSR May 2026).

Sibling of GEPA — same family of "treat prompts as parameters," but with production-shaped scaffolding around the optimization core.

<!--
- The algorithm is borderline familiar from ML: forward, backward, rank, apply, validate, commit.
- The interesting parts are NOT the loop structure but the safety guards baked into each step.
- Next slide: the cathedral.
-->

---

# The actual differentiator — cathedral of safety guards

| Guard | Decision ID | What it prevents |
| --- | --- | --- |
| Validation gate mandatory | **D12** | Accepting judge noise as improvement |
| Frontmatter mutation forbidden | **D5** | Routing surface drift |
| Read-only tool sandbox | **D13** | Optimization writing junk to production brain |
| History-intent-first atomic commit | **D8** | Half-written SKILL.md on crash |
| Per-skill DB lock | D14 | Concurrent runs corrupting history |
| Held-out gate | F11 | Overfitting the benchmark |
| Cost preflight | D3 | Surprise mid-run budget burns |
| Bundled-skill gate | D16 | Auto-mutating shipped skills |

**This is the actual differentiator.** Any framework can ask Claude to rewrite a prompt.

Hermes does it with **deployment-engineering**.

<!--
- This is the slide where you slow down and read a couple guards out loud.
- Highlight: D12 is the validation gate (we'll deep-dive in 3 slides).
- D5 is what keeps the optimizer from breaking routing.
- D13 is why the optimizer can't accidentally trash your production database.
- The next 4 slides walk through D5, D12, D8, D13 with actual source code.
-->

---

# D5 — Frontmatter mutation forbidden

**What:** Edits can only target the body slice after `---\n`. Anchors that resolve into frontmatter are auto-rejected.

**Why:** Frontmatter declares the skill's *routing surface* — `triggers:`, `brain_first:`. If the optimizer rewrote `triggers:` it would silently change WHEN the skill fires without changing WHAT it does. A behavioral change invisible to rollouts.

```typescript
// gbrain/src/core/skillopt/apply-edits.ts
export function applyEdit(text: string, edit: EditOp): EditResult {
  const split = splitFrontmatter(text);
  const body = split.body;
  const bodyStart = split.bodyStart;

  const result = applyEditToBody(body, edit, bodyStart);
  if (result.outcome === 'rejected') return result;

  // Reassemble: frontmatter + new body.
  const newText = text.slice(0, bodyStart) + result.newText;
  return { outcome: 'applied', edit, newText };
}
```

**General lesson:** *Mutations target only the thing you're measuring.*

<!--
- The trick: frontmatter is what other systems INDEX on. Body is what the AGENT READS.
- If you let the optimizer touch frontmatter, you can break trigger routing without anyone noticing.
- This is the "fences and load-bearing walls" principle.
-->

---

# D12 — Validation gate: median-of-3 + epsilon=0.05

**What:** Every sel-task runs the judge 3 times, take the median. Only accept if median > best by **more than 0.05**.

**Why:** LLM judges flip ±0.10 between runs from the same input. Without this gate you accept noise.

```typescript
// gbrain/src/core/skillopt/validate-gate.ts
For each sel-task t in selSet:
  scores[t] = median([
    scoreTrajectory(rollout(candidate, t), judge),  // run 1
    scoreTrajectory(rollout(candidate, t), judge),  // run 2
    scoreTrajectory(rollout(candidate, t), judge),  // run 3
  ])
sel_score = mean(scores)
if sel_score > best_score + 0.05: ACCEPT
else: REJECT
```

**Cost trick:** 3× rollouts, but candidate-skill prompt is cached (D11) → effective cost ~1.3×, not 3×.

<!--
- This is the slide where you say: "this is the secret sauce."
- Anyone can ask Claude to rewrite a prompt. Knowing whether the rewrite is GENUINELY BETTER is hard. D12 is how SkillOpt knows.
- The 0.05 epsilon margin is what separates "accepted improvement" from "accepted noise."
-->

---

# D8 — History-intent-first atomic commit

**5-step write order** so crash mid-sequence is recoverable:

```
1. history.json      → append {status: 'pending', ...}
2. versions/vNNNN.md → snapshot of candidate
3. best.md           → pointer copy
4. SKILL.md          → canonical (THIS is the commit step)
5. history.json      → flip pending → committed
```

**Crash recovery:** if `pending` row exists with no `committed` counterpart → remove pending, delete snapshot, revert `best.md` to prior version.

**Layout produced:**
```
skills/<name>/skillopt/
  history.json
  best.md
  versions/
    v0001_e1_s1.md    ← per-step snapshots, sha8 + timestamp
    v0002_e1_s2.md
```

**General lesson:** *A prompt's history is part of its API. Make it inspectable, recoverable, blameable.*

<!--
- Look at the layout. Every accepted version is a file with sha8 + timestamp + epoch + step.
- You can git-blame your prompt evolution. You can roll back to v0042 in 2 seconds.
- This is what "deployable artifacts" looks like.
-->

---

# D13 — Read-only tool sandbox in rollouts

**What:** Rollouts run with a tool allowlist that **excludes write ops** (`put_page`, `submit_job`, `file_upload`).

**Why:** Without this, the optimizer might propose *"always write a new GBrain page when answering"* — and after one run you'd have thousands of junk pages in production.

**For write-flavored skills, F10 (planned):**

```typescript
// gbrain/src/core/skillopt/write-capture.ts
/*
 * F10 — enable --write-capture and the rollout's put_page
 * calls land in an in-memory virtual brain rather than
 * persisting to the user's real DB. The judge sees the
 * captured virtual writes.
 */
```

**General lesson:** *Optimization is a different trust tier than production.*

<!--
- This is foreshadowing the R2 finding.
- The sandbox is read-only - which is great for safety, but also means rollouts don't see the same tool ecosystem production sees.
- We'll see in 5 slides why this matters.
-->

---

# Round 1 — three optimizers, same benchmark, three different results

10-question hand-crafted benchmark · hybrid judge (rules + Gemini 2.5 Flash)

| Method | Mean score | Δ vs baseline | What it taught |
| --- | --- | --- | --- |
| Baseline (13-line SOUL) | 0.607 | — | reference |
| **Direct LLM rewrite** | **0.687** | **+0.079** | Real production traces transfer |
| GEPA (custom minimal loop) | 0.632 | +0.025 | Vacuum-mode partial transfer |
| GBrain SkillOpt | 0.607 | 0.000 | Synthetic benchmark → no signal |

**Surprise:** the simplest method won.

Direct LLM rewrite had the **richest optimization signal** — real bot outputs, real rule failures, real LLM judge reasoning. The fancier algorithms had weaker signals and underperformed.

<!--
- This is the R1 punchline.
- The "fancier" algorithms (GEPA, SkillOpt) underperformed not because the algorithms were worse, but because the SIGNAL they were optimizing against didn't match production.
- This sets up R2: we wanted to make SkillOpt succeed by feeding it a better signal.
-->

---

# Round 2 — give SkillOpt production-shaped inputs

What we changed for R2:

|  | R1 | R2 |
| --- | --- | --- |
| Benchmark | Bootstrap-generated synthetic | Hand-crafted Curation-Labs questions |
| Rule judges | `tool_called`, `min_citations`, generic regex | + Slack hyperlink regex, decline phrases, topic keywords |
| Epochs × batch | 2 × 5 | **5 × 10** |
| Pricing patch | not yet applied (errored at preflight) | Applied to `model-pricing.ts` + `anthropic-pricing.ts` |
| Total rollouts | 65 | 146 |

**Real cost:** ~$0.50 via OpenRouter.

One thing we explicitly did **NOT** change: rollouts still run in vacuum-mode (no real GBrain access). That's a v1 SkillOpt limitation — and it's exactly what comes back to bite us.

<!--
- The setup looks reasonable - bigger budget, better benchmark, better judges.
- But the vacuum-mode limitation persists. Foreshadow.
-->

---

# R2 audit — the validation gate worked perfectly

5 epochs, 1 accepted, 4 rejected:

| Epoch | Sel-score | Edits | Delta | Accepted? | Reason |
| --- | --- | --- | --- | --- | --- |
| 1 | 0.000 | 3/3 | −0.050 | ❌ | `below_baseline` |
| 2 | 0.000 | 4/4 | −0.050 | ❌ | `below_baseline` |
| **3** | **0.200** | **3/2** | **+0.150** | **✅ accepted** | (3× the 0.05 epsilon margin) |
| 4 | 0.000 | 1/1 | −0.200 | ❌ | `below_baseline` |
| 5 | 0.100 | 1/1 | −0.100 | ❌ | `below_baseline` |

**Outcome: `accepted`, best_sel_score = 0.200.**

The validation gate refused 4 candidates that would have passed simpler "accept on improvement" logic. The accepted edit beat baseline by **3× the epsilon threshold**. This is **exactly** the contract D12 promises.

<!--
- This is the "validation gate is the secret sauce" slide.
- 4 rejected, 1 accepted, with the accepted one beating epsilon by 3x.
- Show: D12 is not theoretical — it's actively refusing real candidates.
-->

---

# What the accepted edit looks like

```diff
 When someone asks you a question:
-1. Search the knowledge base using your available search tools
+1. Search the knowledge base using the `search` tool (not `query`
+   or other tool names) — call `search` at least once for every
+   user question
 2. Synthesize a clear, cited answer
 3. Always surface 2-3 related pages the user might find useful
 4. Always write a full answer — minimum 3-5 sentences
 5. Use Slack markdown: *bold*, _italic_, `code`, and bullet points
+6. Format every hyperlink — citations and related pages — using
+   Slack link syntax: `<https://notion.so/page-url|Page Title>`.
+   This is required. Never use Markdown `[text](url)` format.
```

**Two surgical mutations** — not a rewrite. The optimizer learned to make minimum-diff edits via D9's tagged-result patches.

Each edit targets one specific rule check that was failing.

<!--
- Show this on screen for ~30 seconds while you read.
- Compare mentally: Direct LLM rewrite was 39 lines. This is 2 lines.
- Surgical edits are auditable, reversible, less likely to introduce subtle regressions.
- ...usually. Next slide: what happened when we deployed this.
-->

---

# R2 production — the money slide

**Deploy the accepted SOUL → measure on the real CurationBot:**

| Method | Production score | Δ vs baseline |
| --- | --- | --- |
| Baseline | 0.607 | — |
| Direct LLM rewrite (R1) | 0.687 | +0.079 |
| GEPA (R1) | 0.632 | +0.025 |
| **R2 SkillOpt (sel-set ✅)** | **0.485** | **−0.122** |

**The first response began with:**

```
🔧 Auto-repaired tool name: 'search' -> 'web_search'
Based on my knowledge as CurationBot and the available
internal information, here's Curation Labs' product strategy...
```

The optimizer told the bot to use a tool literally named `search`. The real GBrain MCP exposes it as `mcp__gbrain__search`. Hermes auto-repaired to `web_search`. **The bot pulled from the public internet instead of Notion.**

<!--
- This is the punchline. Pause here.
- The validation gate did its job. The accepted SOUL scored higher on the rule judges.
- But the rule judges measured "did some tool named search get called" - not "did GBrain get queried."
- Vacuum-mode rollouts gave the optimizer no signal about real tool names. So it confidently broke production.
-->

---

# The lesson

**A higher score during optimization is meaningless if the optimization environment doesn't match production.**

The score isn't the signal. It's a **projection** of the signal.

| What the validation gate guarantees | What it cannot guarantee |
| --- | --- |
| The judge agrees the candidate is better | The candidate is better *in deployment* |
| The improvement clears noise (epsilon margin) | The rollout environment matches production |
| Atomic versioning preserves rollback | The signal matches reality |

**Hermes's deployment-engineering — validation, versioning, audit, sandbox — is genuinely valuable.** It just doesn't close the rollout/production gap.

That gap is the **next frontier**, not a flaw in the algorithm.

<!--
- This is your closer. Don't rush it.
- The mechanism is real and works. The signal is the bottleneck.
- F10 (mocked-write capture) and a real-runtime evaluator would close part of the gap.
- The wider lesson: production fidelity > algorithm sophistication.
-->

---

# Where this goes

**What we proved:**

1. ✅ Skills as versioned, deployable artifacts (D8 atomic commits)
2. ✅ Validation gate refuses real regressions (D12, 4/5 in R2)
3. ✅ Optimizer reasoning is captured per attempt (rejected.json)
4. ✅ Brain + body co-evolution path exists (gbrain skillopt → SKILL.md)

**What's still open:**

- Vacuum-mode rollouts (v1 limitation — F10 closes part of it)
- Pricing-table OpenRouter coverage (we patched, needs upstream)
- Benchmark quality remains the bottleneck
- Phases 2-5 in Nous self-evolution repo (tool descriptions, system prompts, code)

**Bigger picture:** *prompts as managed artifacts with a lifecycle, not strings you maintain by hand.* That's what self-evolving agents actually means.

<!--
- Forward-looking close.
- Mention: F10 (write-capture) hooks already exist in src/core/skillopt/write-capture.ts - just not CLI-wired yet.
- The validation+versioning+sandbox triple is what makes this trustable enough to consider production.
-->

---

# Demo

`@curationlabbot` in Slack · ask it anything about Curation Labs

```
ls ~/.gbrain/audit/skillopt-2026-W24.jsonl
```

```
ls ~/skillopt-r1/skills/curationbot-soul/skillopt/
   ├── history.json
   ├── best.md
   ├── rejected.json
   └── versions/
       ├── v0001_e1_s1.md
       └── v0002_e1_s2.md
```

<br>

**Repo:** `curation-labs/curation-lab-bot`
**Branch:** `skill-evolution-r1` (PR #4 + commit `c5894de`)

<!--
- Live demo: DM the bot in Slack with a question from the audience.
- Show the audit log: cat ~/.gbrain/audit/skillopt-*.jsonl | jq .
- Show the versions/ directory.
- Show the diff between baseline and v0001.
- This is what "deployable, versioned, auditable skills" actually looks like.
-->

---

# Q&A

<br><br>

**Backup material:**

- `ALGORITHM.md` — full decision walkthrough with source
- `REJECTED-BUFFER-ANALYSIS.md` — "complementary lessons" pattern from rejected candidates
- `REPORT.md` — top-level R2 writeup
- `audit-r2.jsonl` — raw audit
- `skillopt-state/rejected.json` — every optimizer attempt + reasoning

<!--
Q&A prep:
- "How is this different from DSPy?" → DSPy is framework-agnostic; SkillOpt is runtime-coupled, ships deployment-safety with it.
- "How is this different from GEPA?" → Same algorithm family; SkillOpt adds atomic versioning, validation gate, audit, sandbox.
- "What's the biggest failure mode?" → Benchmark quality. Garbage benchmark + perfect algorithm = no improvement (or worse: confident regression).
- "Cost?" → ~$1.42/optimization run for our setup. Affordable for a small team's core agents.
- "Does this beat manual?" → R1 showed Direct LLM rewrite (basically "ask Claude to fix it") wins on score. SkillOpt's win is in MANAGEABILITY, not score - versioned, validated, recoverable. That's the right tradeoff for production.
-->
