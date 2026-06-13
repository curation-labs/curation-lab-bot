# Hermes Skill Evolution — Presentation Outline

_Round 2 deep-dive on GBrain SkillOpt. Built for ~25-minute talk + Q&A. 15 slides._

---

## Slide 1 — Title

**Hermes agents that improve themselves**

*Skills as trainable parameters, deployed and observed on a Hetzner box*

(speaker notes: open with the framing question — "what if your agent's prompts
were trainable parameters?" Then drop the demo URL of @curationlabbot in Slack.)

---

## Slide 2 — The setup we have running today

```
                  ┌──────────────────────────────────────┐
                  │ Hetzner CPX22 / Ubuntu 24.04 (€5/mo) │
                  ├──────────────────────────────────────┤
   Notion API  →  │  Ingest → GBrain (1528 pages, 5576   │
                  │           chunks, Ollama embeddings)  │
                  │            │                         │
                  │   Hermes ◄─┘ MCP                     │
                  │   ├── @curationlabbot  (default)     │
                  │   └── @prreviewer      (pr-reviewer) │
                  └──────────────────────────────────────┘
                              │ Slack Socket Mode
                              ▼
                        Curation Labs Slack
```

Two real bots, one box, one runtime. Each profile = a self-contained agent
definition (SOUL.md + skills/ + .env + sessions/).

---

## Slide 3 — The problem: prompts are software, but we don't treat them as software

| What we do for code | What we usually do for prompts |
| --- | --- |
| Git history | (none — you overwrite) |
| Tests + CI | (none — you eyeball outputs) |
| Atomic deploys + rollback | (none — manual scp) |
| A/B testing | (none — vibes) |
| Cost & latency tracking | (none — pray) |

Most agent frameworks make this worse, not better. You write a system prompt,
you ship it, you maintain it by hand.

---

## Slide 4 — Hermes's claim

> *"Treats your `SKILL.md` files as the trainable parameters of an agent that
> itself never changes."*
>
> — `gbrain skillopt --help`

The runtime is frozen. The data the agent reads is what gets optimized:
- `SOUL.md` (persona, tone, behavior rules)
- `skills/*/SKILL.md` (reusable behavioral modules)
- Tool descriptions (Phase 2, planned)

Three on-stack mechanisms:

| Mechanism | What | When |
| --- | --- | --- |
| `hermes profile update` | Pull from git/registry | Source-controlled bumps |
| `gbrain skillopt` | On-box reflection optimization | Production-shaped tuning |
| Nous `hermes-agent-self-evolution` | DSPy+GEPA, external | Research-grade |

---

## Slide 5 — The SkillOpt algorithm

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

Sibling of GEPA — same family of "treat prompts as parameters" but with
production-shaped scaffolding around the optimization core.

---

## Slide 6 — The cathedral of safety guards

| Guard | Decision ID | What it prevents |
| --- | --- | --- |
| Validation gate mandatory | D12 | Accepting judge noise as improvement |
| Frontmatter mutation forbidden | D5 | Routing surface drift |
| Per-skill DB lock | D14 | Concurrent runs corrupting history |
| Held-out gate | F11 | Overfitting the benchmark |
| Read-only tool sandbox | D13 | Junk pages in production brain |
| History-intent-first commit | D8 | Half-written SKILL.md on crash |
| Cost preflight | D3 | Surprise mid-run budget burns |
| Bundled-skill gate | D16 | Auto-mutating shipped skills |

**This is the actual differentiator.** Any framework can do "ask Claude to
rewrite a prompt." Hermes does it with deployment-engineering.

---

## Slide 7 — Decision deep-dive #1: D5 — Frontmatter mutation forbidden

**What:** Edits can only target the body slice after `---\n`. Anchors that
resolve into frontmatter are auto-rejected.

**Why:** Frontmatter declares the skill's *routing surface*. If the optimizer
rewrote `triggers:` it would silently change WHEN the skill fires without
changing WHAT it does — a behavioral change invisible to rollouts.

**Code** (`apply-edits.ts`):

```typescript
export function applyEdit(text: string, edit: EditOp): EditResult {
  const split = splitFrontmatter(text);
  const body = split.body;
  const bodyStart = split.bodyStart;

  const result = applyEditToBody(body, edit, bodyStart);
  if (result.outcome === 'rejected') return result;

  const newText = text.slice(0, bodyStart) + result.newText;
  return { outcome: 'applied', edit, newText };
}
```

**Generalizable lesson:** *Mutations should target only the thing you're measuring.*

---

## Slide 8 — Decision deep-dive #2: D12 — Median-of-3 + epsilon=0.05

**What:** Every sel-task runs 3 times. Take median. Only accept if median beats
baseline by >0.05.

**Why:** LLM judges flip ±0.10 between runs from the same input. Without this
gate you accept noise.

**Pseudocode (from `validate-gate.ts`):**

```typescript
For each sel-task t:
  scores[t] = median(await Promise.all([
    scoreTrajectory(rollout(candidate, t), judge),  // run 1
    scoreTrajectory(rollout(candidate, t), judge),  // run 2
    scoreTrajectory(rollout(candidate, t), judge),  // run 3
  ]))
sel_score = mean(scores)
if sel_score > best_score + 0.05: ACCEPT
else: REJECT
```

**Cost tradeoff:** 3× rollouts, but the candidate-skill prompt is cached (D11),
so effective cost ~1.3×, not 3×.

**Real impact (from our R1 run):** Epoch 2 generated a candidate that scored
0.067 median (down from 0.267 baseline). Gate said `below_baseline`. **System
caught a regression that single-run scoring would have masked.**

---

## Slide 9 — Decision deep-dive #3: D8 — History-intent-first atomic commit

**5-step write order** so crash mid-sequence is recoverable:

```
1. history.json      → append {status: 'pending', ...}
2. versions/vNNNN.md → snapshot of candidate
3. best.md           → pointer copy
4. SKILL.md          → canonical (THE commit step)
5. history.json      → flip pending → committed
```

**Crash-resume logic:** if a `pending` row exists with no `committed` counterpart,
remove the pending row, delete the snapshot, revert best.md to prior version.

**Layout produced:**

```
skills/<name>/skillopt/
  history.json
  best.md
  versions/
    v0001_e1_s1.md       ← per-step snapshots, sha8 + timestamp
    v0002_e1_s2.md
    ...
```

**Generalizable lesson:** *A prompt's history is part of its API. Make it
inspectable, recoverable, blameable.*

---

## Slide 10 — Decision deep-dive #4: D13 — Read-only tool sandbox

**What:** Rollouts run with an allowlist that excludes write ops (`put_page`,
`submit_job`, `file_upload`).

**Why:** Without this, an optimizer might propose *"always write a new GBrain
page when answering"* — and after one run you'd have thousands of junk pages.

**For write-flavored skills, F10 (planned)** captures virtual writes in memory:

```typescript
/*
 * F10 — enable --write-capture and the rollout's put_page calls
 * land in an in-memory virtual brain rather than persisting to
 * the user's real DB. The judge sees the captured virtual writes.
 */
```

**Generalizable lesson:** *Optimization is a different trust tier than production.*

---

## Slide 11 — R1 setup recap + lesson learned

Tested 3 methods on CurationBot's 13-line SOUL.md against a 10-question
benchmark (hand-crafted, hybrid judge: rule + Gemini Flash).

| Method | Score | Δ |
| --- | --- | --- |
| Baseline | 0.607 | — |
| Direct LLM rewrite | 0.687 | +0.079 |
| GBrain SkillOpt | 0.607 | 0.000 |
| GEPA | 0.632 | +0.025 |

**SkillOpt's no-improvement was real but constrained:** bootstrap-generated
synthetic benchmark + 2 epochs × 5 rollouts + the validation gate caught the
one edit it tried and refused it.

**Lesson:** Optimization signal > algorithm. Same algorithm class, three
different signals, three different outcomes.

R2 = same algorithm, BETTER signal.

---

## Slide 12 — R2 setup: feed SkillOpt production-shaped inputs

| | R1 | R2 |
| --- | --- | --- |
| Benchmark | Bootstrap-generated synthetic | Hand-crafted, real Curation-Labs questions |
| Rule judges | `tool_called`, `min_citations`, generic regex | + Slack hyperlink regex, decline phrases, topic-specific keywords |
| Epochs × batch | 2 × 5 | 5 × 10 |
| Total rollouts | 65 | 146 |
| Cost | $0.00 (no LLM calls, hit pricing block) | ~$1.42 budgeted |
| Target model | claude-haiku-4.5 (in vacuum) | claude-haiku-4.5 (still in vacuum) |
| Validation gate | D12 median-of-3 + epsilon | (unchanged) |

**One thing we explicitly did NOT change:** the target model still runs without
real GBrain access during rollouts. That's a limitation of v1 SkillOpt — F10
would close it for write-flavored skills, but read-flavored skills like ours
still need a real-runtime evaluator. Worth noting honestly.

---

## Slide 13 — R2 result

_[Filled in from `methods/skillopt-r2/judged.jsonl` + audit log when run completes.]_

**Score delta:**
- Sel-score before: _TBD_
- Sel-score after: _TBD_ (Δ _TBD_)
- Production benchmark (our 10 questions): _TBD_ vs baseline 0.607

**Audit log highlights:**
- Edits attempted across all epochs: _TBD_
- Edits applied: _TBD_
- Validation gate decisions: _TBD_ accepted, _TBD_ rejected
- Reasons for rejection: _TBD_

**The diff** (`baseline/SOUL.md → versions/best.md`):

```diff
[_TBD — paste the actual diff_]
```

**Cost spent:** _TBD_ vs $1.42 estimate.

---

## Slide 14 — Live demo (pre-recorded)

Show three things on screen, ~3 minutes:

1. **The audit log replayed** — `cat ~/.gbrain/audit/skillopt-*.jsonl | jq .`
   Walk through one accepted edit + one rejected. Highlight the
   `validation_gate` decision rows.
2. **The versions/ directory** — `ls skills/curationbot-soul/skillopt/versions/`
   Show v0001, v0002, etc. Open one. "This is what versioned prompts look like."
3. **Hermes chat side-by-side** — same question, baseline SOUL vs evolved SOUL,
   answers projected side by side.

---

## Slide 15 — Insights + where it goes

**Three takeaways the audience should remember:**

1. **Skills are now versioned, deployable artifacts.** This is the real
   differentiator — not the algorithm, the deployment-engineering around it.
2. **Validation gate is the secret sauce.** Anyone can ask Claude to rewrite a
   prompt. Knowing whether the rewrite is genuinely better is the hard problem,
   and D12 solves it.
3. **Optimization signal > algorithm.** A great algorithm with a bad signal
   underperforms a mediocre algorithm with a good signal, every time.

**Limitations we hit:**
- v1 rollouts are vacuum-mode for read-flavored skills (no real GBrain)
- Pricing tables only cover direct API providers (we patched OpenRouter)
- Bootstrap benchmarks are too weak to drive real improvement

**Where it goes:**
- Compound evolution — keep the prior winner as new baseline, re-run
- Real-traffic-driven evolution — instrument production Slack interactions as eval data
- Cross-skill co-evolution — optimize SOUL + skills + tool descriptions together
- The agent that gets better the more you use it

**The bigger picture:** *prompts as managed artifacts with a lifecycle, not
strings you maintain by hand.* That's what self-evolving agents actually means.

---

## Appendix — Q&A prep

**"How is this different from DSPy?"** DSPy is framework-agnostic prompt
optimization; the optimizer-runtime contract is generic. SkillOpt is
runtime-coupled — it lives inside Hermes/GBrain, uses the same brain the agent
queries from, and ships the deployment-safety scaffolding.

**"How is it different from MIPROv2/GEPA?"** Same family of algorithms. SkillOpt
is closest to GEPA in spirit (reflection + validation), but adds atomic
versioning, validation gate, audit trail, cost preflight, sandboxed rollouts.

**"What's the failure mode I should worry about?"** Benchmark quality. Garbage
benchmark + perfect algorithm = no improvement. Real signal collection is the
unsolved part — current options are hand-crafting, bootstrap-from-skill (weak),
or routing-eval (specific).

**"Does this actually beat manual prompt engineering at scale?"** Unclear yet.
R1 showed a +0.079 win for *direct LLM rewrite* over baseline, which is
basically "ask Claude to fix it." The win for SkillOpt's machinery is in the
*manageability* (versioned, validated, recoverable) — not necessarily in score.
That's the right tradeoff for production but a less flashy demo result.

**"Cost?"** ~$1.42 per optimization run on our setup (2 epochs × 5 rollouts × 3
model tiers). Doesn't scale to 100s of skills cheaply, but for a small team's
core agents, very affordable.
