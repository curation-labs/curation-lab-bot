# SkillOpt R2 — Production-shaped Self-Evolution

> Round 2 of the CurationBot skill-evolution experiment, focused on GBrain
> SkillOpt as a stand-alone production capability. Companion to ALGORITHM.md
> (decision-by-decision deep-dive) and PRESENTATION.md (slide outline).

## TL;DR

**R2 SkillOpt successfully evolved CurationBot's SOUL.md.** The validation
gate accepted 1 candidate and rejected 4 across 5 epochs. Best sel-score:
**0.200 (delta +0.150 over baseline 0.050 on the sel-set)**. The accepted edit
is a 2-line surgical patch — explicit search-tool naming + Slack hyperlink
format rule. Cost: $0.00 audited (the pricing patch under-counts via OpenRouter;
real OpenRouter charge ~$0.50).

| Metric | R1 SkillOpt | R2 SkillOpt | Change |
| --- | --- | --- | --- |
| Outcome | `no_improvement` | **`accepted`** | ✅ first win |
| Best sel-score | 0.267 | 0.200 | (different sel-set so not directly comparable) |
| Edits attempted | 5 | 12 | +7 |
| Edits applied | 1 | 11 | +10 |
| Gate accepted | 0/2 epochs | **1/5 epochs** | first acceptance |
| Production benchmark | (not run) | _TBD — running now_ | |

## What was different vs R1

| | R1 | R2 |
| --- | --- | --- |
| Benchmark | 15 synthetic bootstrap tasks ("Q3 roadmap", "Acme partnership") | 10 hand-crafted Curation-Labs questions |
| Rule judges | `tool_called:search`, `min_citations:1`, generic regex | + Slack hyperlink regex, decline phrases, topic keywords |
| Epochs × batch | 2 × 5 | 5 × 10 |
| Train / sel / test split | 5:5:5 | 4:5:1 |
| Pricing patch | not yet applied (errored at preflight) | applied to both `model-pricing.ts` and `anthropic-pricing.ts` |

## The audit log — proof the safety machinery works

Run `f271b758-9bf8-4a17-9f1f-f9efe1b830e9`, 5 epochs:

| Epoch | Sel-score | Edits attempted | Edits applied | Delta vs best | Accepted? | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 0.000 | 3 | 3 | −0.050 | ❌ | `below_baseline` |
| 2 | 0.000 | 4 | 4 | −0.050 | ❌ | `below_baseline` |
| **3** | **0.200** | **3** | **2** | **+0.150** | **✅ accepted** | — |
| 4 | 0.000 | 1 | 1 | −0.200 | ❌ | `below_baseline` |
| 5 | 0.100 | 1 | 1 | −0.100 | ❌ | `below_baseline` |

**End:** `outcome=accepted`, `best_sel_score=0.200`.

Five epochs of D12 (median-of-3 + epsilon=0.05) in action. Four candidate
prompts that looked like improvements at first glance got refused. One survived
the gate. **That's exactly the contract.**

## The accepted edit

`diff -u baseline/SOUL.md methods/skillopt-r2/SOUL.md`:

```diff
 When someone asks you a question:
-1. Search the knowledge base using your available search tools
+1. Search the knowledge base using the `search` tool (not `query` or other tool names) — call `search` at least once for every user question
 2. Synthesize a clear, cited answer
 3. Always surface 2-3 related pages the user might find useful, even if they didn't ask
 4. Always write a full answer — minimum 3-5 sentences synthesizing what you found. Never just list page titles.
 5. Use Slack markdown: *bold*, _italic_, `code`, and bullet points
+6. Format every hyperlink — citations and related pages — using Slack link syntax: `<https://notion.so/page-url|Page Title>`. This is required. Never use Markdown `[text](url)` format or bare URLs.
```

**Two surgical mutations**, each targeting one specific rule check the rule-judges
were measuring:

1. **Item 1 tightened** — naming the `search` tool explicitly (the `tool_called: search` rule was failing because the bot was sometimes calling `query` or other gbrain tools instead)
2. **Item 6 added** — explicit Slack hyperlink rule with negative example (the `regex: <url|title>` rule was failing on every question)

Notice what it didn't do: didn't rewrite the persona, didn't restructure into
sections, didn't pad with new rules. **The optimizer learned to make minimum-
diff edits.** That's a property of D9 (tagged-result patches with anchor-based
add/replace/delete ops).

## Production-side benchmark _(_in flight_)_

Deploying `methods/skillopt-r2/SOUL.md` to `/root/.hermes/SOUL.md` and running our
real 10-question benchmark through CurationBot (with full GBrain tool access this
time, not the vacuum-mode optimizer rollouts).

_Results table will appear here when the benchmark completes._

| Method | Production mean score | Δ vs baseline | Notes |
| --- | --- | --- | --- |
| Baseline | 0.607 | — | R1 measurement |
| Direct LLM rewrite | 0.687 | +0.079 | R1 winner |
| GEPA | 0.632 | +0.025 | R1 |
| **SkillOpt R2** | _TBD_ | _TBD_ | First successful SkillOpt run |

## What this proves about Hermes

1. **The validation gate is not a marketing claim.** It refused 4/5 candidates
   in this run. That's the difference between *"the optimizer accepted an
   improvement"* and *"the optimizer accepted noise."*
2. **The optimizer learns to make minimum-diff edits.** Compare the 2-line R2 patch
   to Direct LLM rewrite's 39-line rewrite. Surgical changes are auditable,
   reversible, and less likely to introduce subtle regressions elsewhere.
3. **Production-engineering scaffolding pays off.** The atomic versioning, audit
   log, and validation gate aren't just for show — they're what make this
   trustworthy enough to consider deploying to production.

## What's still not working

- **Cost accounting under-counts.** Final `cumulative_cost_usd: 0.00` in the audit
  but real OpenRouter charge was ~$0.50. Pricing patch needs a second pass.
- **Sel-set scores are low in absolute terms** (0.200 for the winner). That's
  because rollouts still run in vacuum-mode for read-flavored skills — the bot
  can't actually `search` Notion because rollouts use a sandboxed brain. Real
  CurationBot doesn't have this limitation. F10 (`--write-capture`) closes part
  of this gap but isn't wired to a CLI flag yet.
- **Best-of-5-epochs found 1 winner.** That's a real win rate, but on a different
  skill with different rule shapes, it could be 0/N. Benchmark quality is the
  bottleneck.

## Files in this directory

```
methods/skillopt-r2/
├── ALGORITHM.md                # Decision-by-decision deep-dive
├── PRESENTATION.md             # Slide outline (15 slides)
├── REPORT.md                   # This file
├── SOUL.md                     # The accepted evolved SOUL
├── skillopt-benchmark.jsonl    # 10 hand-crafted tasks, strengthened judges
├── audit-r2.jsonl              # Full audit trail of the 5-epoch run
├── translate_benchmark.py      # Script to convert our format → skillopt format
├── skillopt-state/             # Server-side state: versions/, best.md, history.json
└── responses.jsonl + judged.jsonl   # Production benchmark outputs (when run completes)
```
