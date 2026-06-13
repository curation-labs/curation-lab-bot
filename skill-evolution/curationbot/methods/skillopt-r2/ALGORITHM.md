# GBrain SkillOpt — algorithm deep-dive

> Material for the round-2 presentation. Source code excerpts from
> `/root/.bun/install/global/node_modules/gbrain/src/core/skillopt/` on the
> Hetzner box (gbrain 0.42.40.0).

## One-line claim

**Treats `SKILL.md` as the trainable parameters of an agent that itself never changes.**

The agent runtime is frozen. The data the agent reads — its persona, behavior rules,
tool descriptions — is what gets optimized.

## The 6-step loop

```
For each step:
  1. Forward pass    — run candidate skill against batch from D_train
  2. Backward pass   — 2 reflect calls (failures + successes) propose edits
  3. Rank + clip     — top-N edits within LR budget (cosine schedule)
  4. Apply           — D9 tagged-result patches (frontmatter forbidden D5)
  5. Validation gate — D12 median-of-3 + epsilon=0.05
  6. Commit          — D8 history-intent-first 5-step atomic write
```

Files under `src/core/skillopt/`:

| File | What it does |
| --- | --- |
| `orchestrator.ts` | The main loop above |
| `rollout.ts` | Forward pass — runs the agent with the candidate skill |
| `reflect.ts` | Backward pass — LLM reflects on failures + successes |
| `apply-edits.ts` | Step 4 — tagged-result patches with D5 frontmatter guard |
| `validate-gate.ts` | Step 5 — median-of-3 + epsilon |
| `version-store.ts` | Step 6 — D8 atomic 5-step commit |
| `lr-schedule.ts` | Cosine LR (max edits per step decays over epochs) |
| `lock.ts` | D14 per-skill DB lock |
| `bootstrap-benchmark.ts` | D15 review-sentinel bootstrap |
| `held-out.ts` | F11 held-out gate (for in-place bundled mutation) |
| `write-capture.ts` | D13 read-only sandbox + F10 virtual writes |
| `audit.ts` | Append-only audit JSONL (per-week-rotated) |
| `checkpoint.ts` | Resume from interrupted run |

## The "decisions" — what each design choice prevents

The doc names every architectural choice with a letter+number (D5, F11, etc.) so
you can argue with them later. Four of the most consequential, with actual code:

### D5 — Frontmatter mutation forbidden

**What:** Edits can only target the body slice (after the closing `---\n` fence). Any
edit whose anchor would resolve into the frontmatter is rejected to the
rejected-buffer.

**Why:** Frontmatter declares the skill's *routing surface* — `triggers:`,
`brain_first:`, the trigger glob list — which other parts of gbrain match on. If
the optimizer could rewrite `triggers: ["search-related"]` to
`triggers: ["literally-everything"]`, the skill would become unfindable or
over-firing without any observable behavior change in the rollouts. Mutations
must target only the thing we're actually measuring.

**Code** (`src/core/skillopt/apply-edits.ts`):

```typescript
/**
 * Apply one edit to skill text. Returns tagged result (D9).
 *
 * The input `text` MUST be the full SKILL.md content (frontmatter included).
 * We split off the frontmatter internally so the optimizer can never
 * accidentally mutate `triggers:`, `brain_first:`, etc. (D5).
 */
export function applyEdit(text: string, edit: EditOp): EditResult {
  const split = splitFrontmatter(text);
  const body = split.body;
  const bodyStart = split.bodyStart;

  // Apply the edit to the body slice only.
  const result = applyEditToBody(body, edit, bodyStart);
  if (result.outcome === 'rejected') return result;

  // Reassemble: frontmatter + new body.
  const newText = text.slice(0, bodyStart) + result.newText;
  return { outcome: 'applied', edit, newText };
}
```

**General lesson:** *Mutations should target only the thing you're measuring.*

### D8 — History-intent-first 5-step atomic write

**What:** Every accepted candidate write touches 4 files in a specific order, with
a "pending" marker that flips to "committed" at the end. Crash mid-sequence is
recoverable.

**Why:** Without this, a crash between "wrote SKILL.md" and "updated history.json"
leaves an orphan SKILL.md that lies about its provenance. With D8, the recovery
logic always knows which state to roll back to.

**Code** (`src/core/skillopt/version-store.ts`):

```typescript
/**
 * SkillOpt version store with history-intent-first atomic write ordering (D8).
 *
 * Each accepted candidate write touches 4 files. We do them in this order
 * so a crash mid-sequence can be cleanly recovered:
 *
 *   1. history.json  — append `{status: 'pending', ...}`
 *   2. versions/vNNNN_eE_sS.md  — snapshot of the candidate
 *   3. best.md  — pointer copy of the candidate (always = current best)
 *   4. SKILL.md  — canonical (THIS is the commit step)
 *   5. history.json  — flip pending → committed
 *
 * Crash-resume logic: if a pending row exists with no committed counterpart,
 * remove the pending row, delete the snapshot, and revert best.md to the
 * prior version (or initial baseline if no prior version exists).
 */
```

**Layout produced:**

```
skills/<name>/skillopt/
  history.json
  best.md
  versions/
    v0001_e1_s1.md          ← per-step snapshots
    v0002_e1_s2.md
    ...
```

**General lesson:** *A prompt's history is part of its API. Make it inspectable, recoverable, blameable.*

### D12 — Validation gate: median-of-3 + epsilon=0.05

**What:** Every sel-task runs the judge 3 times, takes the median. Only accept
candidates whose mean of medians beats baseline by more than 0.05.

**Why:** LLM-as-judge is noisy. A single rollout-and-judge can flip ±0.10 between
runs from the same candidate. Without this gate you'd accept noise. With it,
you accept genuine signal.

**Code** (`src/core/skillopt/validate-gate.ts`):

```typescript
/**
 * SkillOpt validation gate (D12 + D4).
 *
 * D12 — median-of-3 judge runs per sel-task + epsilon=0.05 margin.
 * D4 — parallel sel-task scoring via runWithLimit cap=4.
 *
 * Pseudocode:
 *
 *   For each sel-task t in selSet:
 *     scores[t] = median(await Promise.all([
 *       scoreTrajectory(rollout(candidate, t), judge),  // run 1
 *       scoreTrajectory(rollout(candidate, t), judge),  // run 2
 *       scoreTrajectory(rollout(candidate, t), judge),  // run 3
 *     ]))
 *   sel_score = mean(scores)
 *   if sel_score > best_score + 0.05: ACCEPT
 *   else: REJECT
 *
 * The 3 rollout calls per sel-task share the same candidate-skill prompt
 * which is cached (D11), so the effective cost ~1.3x not 3x.
 */
```

**Concrete impact in R1:** SkillOpt's epoch 2 produced an edit candidate. Sel-score
median dropped from 0.267 → 0.067 (delta −0.20). Gate rejected with reason
`below_baseline`. **The system caught a regression that a single-run scoring
would have masked.**

**General lesson:** *Anyone can ask Claude to rewrite a prompt. The hard part is
knowing whether the rewrite is genuinely better.*

### D13 — Read-only tool sandbox in rollouts

**What:** Rollouts (the "forward pass") run with a tool allowlist that excludes
write ops (`put_page`, `submit_job`, `file_upload`). The optimizer cannot cause
side effects in the brain while exploring candidate skills.

**Why:** Without this, the optimizer might propose "always write a new GBrain page
when answering," and you'd discover thousands of junk pages in your brain after a
single optimization run. The optimizer is a different trust tier than production.

**Code** (`src/core/skillopt/write-capture.ts`):

```typescript
/**
 * SkillOpt write-flavored skill optimization via mocked-write capture (F10).
 *
 * v1 SkillOpt rollouts use a read-only tool allowlist (D13). That works
 * for read-flavored skills (search-then-summarize, query-then-render) but
 * breaks for skills whose job IS to write — `put_page`, `submit_job`,
 * `file_upload`. F10 closes the gap: enable `--write-capture` and the
 * rollout's `put_page` calls land in an in-memory virtual brain rather
 * than persisting to the user's real DB. The judge sees the captured
 * virtual writes (slugs, frontmatter, body) and scores accordingly.
 */
```

**General lesson:** *Optimization is a different trust tier than production. Use
sandboxes that match the skill's deployment surface, with mocked side effects
for skills whose job is to mutate.*

## The "cathedral of safety guards" (full table from the docs)

| Guard | Decision ID | What it prevents |
| --- | --- | --- |
| Validation gate mandatory | D12 | Accepting LLM judge noise as improvement |
| Frontmatter mutation forbidden | D5 | Routing surface drift |
| Per-skill DB lock | D14 | Concurrent runs corrupting history/versions |
| Bundled-skill gate | D16 | Auto-mutating skills shipped with gbrain |
| Held-out gate | F11 | Accepting candidates that overfit their benchmark |
| Bootstrap review sentinel | D15 | Self-referential benchmark gaming |
| Read-only tool sandbox in rollouts | D13 | Optimization writing junk pages to the brain |
| History-intent-first atomic commit | D8 | Half-written SKILL.md on crash |
| Cost preflight | D3 | Surprise mid-run budget exhaustion |
| Dirty-tree refusal | (CLI) | Overwriting uncommitted skill edits |

## What's not in this implementation yet

- **F10 — mocked-write capture for write-flavored skills.** The hooks exist
  (`write-capture.ts`) but `--write-capture` isn't wired to a CLI flag yet.
- **Phase 2+ from the Nous self-evolution repo** — tool description evolution,
  system prompt section evolution, tool implementation code evolution. All marked
  Planned in their README.

## The bigger framing

Most agent frameworks treat prompts as **static configuration**: you write them
once, you maintain them by hand. Hermes/GBrain treats them as **deployable
artifacts with a lifecycle**:

- **Versioned** — every accepted change creates `v0NNN_eE_sS.md` with sha8 + timestamp
- **Validated** — D12 gate prevents noise from being accepted as signal
- **Recoverable** — D8 atomic ordering means crashes don't corrupt state
- **Auditable** — `~/.gbrain/audit/skillopt-YYYY-Www.jsonl` is the full optimization journal
- **Sandboxed** — D13 means optimization side-effects are quarantined

This is the difference between *"ChatGPT can rewrite your prompts"* and
*"your prompt-engineering process is now version-controlled, validated, and
crash-safe."* The algorithm is similar to off-the-shelf prompt optimizers; the
**deployment-engineering scaffolding around the algorithm** is what's unique.
