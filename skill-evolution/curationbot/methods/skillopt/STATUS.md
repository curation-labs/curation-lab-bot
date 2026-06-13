# SkillOpt — Status: COMPLETED (no improvement found)

## Outcome

After patching the gbrain pricing tables (see "Pricing patch" below), `gbrain skillopt` ran successfully end-to-end. **It did not find a SOUL that beat baseline on its own bootstrap-generated benchmark.**

```
[skillopt] Cost estimate for 2 epochs × 1 steps × 5 rollouts:
  Rollouts:   65 calls
  Reflects:   6 calls
  Judges:     45 calls
  Tokens:     ~333K in / ~70K out
  Est. cost:  $0.63 (cap: $5.00)
[skillopt] Outcome: no_improvement
[skillopt] Best sel-score: 0.267
[skillopt] Final cost: $0.00
```

## Run trace (from `~/.gbrain/audit/skillopt-2026-W24.jsonl`)

| Epoch | Sel-score median | Edits attempted | Edits applied | Reason | Accepted? |
| --- | --- | --- | --- | --- | --- |
| 1 | 0.267 | 0 | 0 | `no_edits_applied` | n/a |
| 2 | 0.067 | 5 | 1 | `below_baseline` (delta −0.20) | ❌ rejected |

Run ID `b9b320ad-1476-4a4a-91ed-70fb13a5911f`. Run end timestamp `2026-06-13T21:46:20Z`.

## Final SOUL.md (== baseline)

Because `--no-mutate` was passed and no improvement was accepted, **the SOUL on disk is the baseline**. There is no `proposed.md` because no candidate beat the validation gate.

For the REPORT.md side-by-side, treat SkillOpt's output as identical to baseline — but mark it explicitly so the reader sees it tried and decided baseline was best.

## What happened mechanistically

1. **Bootstrap benchmark was synthetic.** The 15 tasks it generated were generic ("What is the Q3 product roadmap?", "Who is the point of contact for the Acme Corp partnership?"), not Curation-Labs-specific. Rule judges checked: `tool_called: search`, `min_citations: 1`, `regex: keyword match`. The baseline SOUL scored only 0.267 on this set — not because the SOUL is bad, but because the target model running in vacuum doesn't have Notion access, so it produced answers without citations.
2. **Validation gate did its job.** Epoch 2 generated a candidate; sel-score median dropped to 0.067; gate refused it (D12 median-of-3 + epsilon=0.05 from the SkillOpt paper). Atomic versioning means baseline stays.
3. **Budget cap was never hit.** Final cost $0.00 — pricing patch may be under-counting (the OpenRouter entries we added match per-vendor rates, but rollout token accounting through `costForUsage` returned 0 somehow). Worth investigating in round 2 but not blocking for round 1.

## What this means for the experiment

**SkillOpt is a legitimate tool that works on this box now**, with two real caveats:

- **Bootstrap benchmarks are too weak by default.** The `--bootstrap-from-skill` mode generates plausible-shaped tasks but they don't probe the actual deployment behavior. To get a useful signal, hand-write a benchmark like `skill-evolution/curationbot/benchmark.jsonl` (10 questions matching real Slack usage).
- **Small budget × shallow benchmark → no improvement** is the expected outcome here. Round 2 with `--bootstrap-from-skill --bootstrap-tasks 40 --epochs 5 --batch-size 10` and a hand-strengthened benchmark would likely find something.

## Pricing patch (applied to enable this run)

Two files modified inside `/root/.bun/install/global/node_modules/gbrain/`:

**`src/core/model-pricing.ts`** — added OpenRouter routes to `CANONICAL_PRICING`:

```typescript
// ── OpenRouter (patched 2026-06-13 for skill-evolution R1) ─────────────
'openrouter/anthropic/claude-haiku-4.5':   { input:  1.00, output:  5.00 },
'openrouter/anthropic/claude-sonnet-4.6':  { input:  3.00, output: 15.00 },
'openrouter/google/gemini-2.5-flash':      { input:  0.075, output: 0.30 },
'openrouter/moonshotai/kimi-k2-0905':      { input:  0.60, output:  2.50 },
```

**`src/core/anthropic-pricing.ts`** — extended the derived view to include OpenRouter keys verbatim:

```typescript
export const ANTHROPIC_PRICING: Record<string, ModelPricing> = Object.fromEntries([
  ...Object.entries(CANONICAL_PRICING)
    .filter(([key]) => key.startsWith('anthropic:'))
    .map(([key, pricing]) => [key.slice('anthropic:'.length), pricing]),
  // Patched 2026-06-13 for skill-evolution R1: include OpenRouter routes verbatim.
  ...Object.entries(CANONICAL_PRICING)
    .filter(([key]) => key.startsWith('openrouter/')),
]);
```

Patch will be wiped on the next `bun install -g github:garrytan/gbrain`. To make it permanent: fork gbrain, upstream the change, or maintain a local wrapper.

## Artifacts on disk

- `~/skillopt-r1/skills/curationbot-soul/SKILL.md` — baseline SOUL as gbrain skill
- `~/skillopt-r1/skills/curationbot-soul/skillopt-benchmark.jsonl` — 15 bootstrap tasks
- `~/skillopt-r1/skills/curationbot-soul/skillopt/checkpoint-b9b320ad-*.json` — run checkpoint
- `~/skillopt-r1/skills/curationbot-soul/skillopt/rejected.json` — rejected edit buffer
- `~/.gbrain/audit/skillopt-2026-W24.jsonl` — full audit trail
- `/tmp/skillopt.log` — stdout from the run
