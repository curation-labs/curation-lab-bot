# Task: CurationBot SOUL.md skill-evolution — Round 1

_Status: in progress (Phase 5 running). Last updated 2026-06-13._

## Goal

Compare three skill-evolution methods against CurationBot's `SOUL.md`. Deliverable is **one readable document** (`skill-evolution/curationbot/reports/REPORT.md`) with baseline + evolved SOULs, optimizer reasoning, and side-by-side Q&A so the human (jgbae) can be the final judge. Only round 1 — no judge pipeline at the human-judgment level, only an internal judge for the optimization loops.

User-locked scope:
- **Only SOUL.md** (not skills/, not tool descriptions)
- Three methods: Direct LLM rewrite, GBrain SkillOpt, GEPA
- Hybrid judge: rule gate × 0.3 + Gemini 2.5 Flash rubric × 0.7
- CurationBot first; PRReviewer not yet started
- Artifact lives in `skill-evolution/curationbot/`, ships as a PR

## Architecture decisions worth carrying forward

- **Bot execution path:** `hermes chat -q "<question>" -Q` over SSH to `root@167.233.122.38`. Works alongside the running gateway (no PGLite lock contention for short-lived agent sessions). Captured in `skill-evolution/curationbot/run_benchmark.py`.
- **Judge:** Hybrid (rule + Gemini Flash via OpenRouter). Lives in `judge.py`. Same judge spec across all methods → comparable scores.
- **SOUL.md is on the server**, not in the repo. `baseline/SOUL.md` is a frozen scp'd copy. Any method that "deploys" overwrites `/root/.hermes/SOUL.md` and restarts the gateway via `run_benchmark.py --soul ...`.
- **Models used:**
  - Target (executes the bot): `moonshotai/kimi-k2-0905`
  - Optimizer (mutates SOUL): `anthropic/claude-sonnet-4.6`
  - Judge (scores outputs): `google/gemini-2.5-flash`
  - All routed via OpenRouter. Key in `~/.hermes/.env` on the server.

## Phase status

| # | Phase | Status | Output |
| --- | --- | --- | --- |
| 1 | Setup (archive SOUL, benchmark, judge) | ✅ done | `baseline/SOUL.md`, `benchmark.jsonl`, `judge.py`, `run_benchmark.py` |
| 2 | Baseline Q&A | ✅ done | `baseline/responses.jsonl`, `baseline/judged.jsonl`. Mean: **0.607** |
| 3 | Method 1 — Direct LLM rewrite | ✅ done | `methods/direct-rewrite/SOUL.md` (39 lines), `reasoning.md`, `responses.jsonl`, `judged.jsonl`. Mean: **0.687** (+0.080) |
| 4 | Method 2 — GBrain SkillOpt | ⚠ blocked | `methods/skillopt/STATUS.md` — gbrain pricing-table only supports direct Anthropic/OpenAI/Google, not OpenRouter routing |
| 5 | Method 3 — GEPA (custom minimal loop) | 🟡 in flight | Background task. 4/5 iterations done. Best vacuum-mode score gen 3 = 0.918. Still need: deploy evolved SOUL → run real benchmark → judge |
| 6 | Assemble + commit + PR | ⏸ pending | `reports/REPORT.md`, then commit + open PR |

## Key blockers / non-obvious gotchas

1. **GBrain SkillOpt cannot run via OpenRouter** — explicit comment in `src/core/model-pricing.ts`: *"Nested OpenRouter ids (`openrouter:anthropic/claude-...`) intentionally MISS."* Documented in `methods/skillopt/STATUS.md`. Three follow-up options listed there ($5 Anthropic key, patch gbrain pricing, build custom loop).
2. **GEPA "vacuum mode" scores differ from production scores.** The `gepa_loop.py` evaluates candidates by calling the target model with the SOUL as system prompt + the question — no GBrain tool access. So the "0.918" gen-3 score isn't directly comparable to baseline 0.607 (which had GBrain). The final test must deploy the chosen SOUL through the actual server and re-judge.
3. **Empty bot responses on q2/q3 under direct-rewrite SOUL** — likely retrieval struggle in the new SOUL's instructions. Watch for this in the side-by-side Q&A.
4. **Q10 (negative-result question) under baseline returned 0 chars after 148s.** Direct-rewrite fixed it (1777 chars, graceful decline). GEPA TBD.
5. **Python 3.9 on the Mac** — initial `gepa_loop.py` used PEP 604 (`str | None`) which failed. Now uses `Optional[str]`. Don't add 3.10+ syntax.

## Files / artifacts created so far

```
skill-evolution/curationbot/
├── README.md                          # navigation
├── benchmark.jsonl                    # 10 questions × rubric
├── judge.py                           # hybrid judge: rule + Gemini Flash
├── run_benchmark.py                   # SSH-based bot runner (with --resume)
├── generate_report.py                 # assembles REPORT.md
├── baseline/
│   ├── SOUL.md                        # 13-line baseline
│   ├── responses.jsonl                # 10 baseline outputs
│   └── judged.jsonl                   # mean 0.607
├── methods/
│   ├── direct-rewrite/
│   │   ├── rewrite.py                 # one-shot Claude Sonnet 4.6 rewrite
│   │   ├── SOUL.md                    # 39 lines, explicit citation + decline
│   │   ├── reasoning.md
│   │   ├── raw_reply.md
│   │   ├── responses.jsonl
│   │   └── judged.jsonl               # mean 0.687
│   ├── skillopt/
│   │   └── STATUS.md                  # blocker writeup
│   └── gepa/
│       ├── gepa_loop.py               # minimal faithful GEPA (Pareto + reflective mutation)
│       ├── gepa_trace.jsonl           # per-iter log (live-updated)
│       └── [pending: SOUL.md, reasoning.md, summary.json]
```

Branch: `skill-evolution-r1` off `main`.

## Resume instructions (if session dies before completion)

1. **Wait for GEPA loop to finish** — background task `brre2i0lw` (the script that runs gepa_loop.py). When done, `methods/gepa/SOUL.md`, `reasoning.md`, `summary.json` will exist. Trace file is `methods/gepa/gepa_trace.jsonl`. If stuck, check process: `ps aux | grep gepa_loop`.
2. **Run benchmark with the GEPA SOUL through the real server:**
   ```bash
   cd skill-evolution/curationbot
   python run_benchmark.py \
     --benchmark benchmark.jsonl \
     --out methods/gepa/responses.jsonl \
     --label gepa \
     --soul methods/gepa/SOUL.md \
     --timeout 300
   ```
3. **Judge the GEPA responses:**
   ```bash
   OPENROUTER_API_KEY=$(ssh root@167.233.122.38 'grep ^OPENROUTER_API_KEY= ~/.hermes/.env | cut -d= -f2-') \
     python3 judge.py benchmark.jsonl methods/gepa/responses.jsonl --out methods/gepa/judged.jsonl
   ```
4. **Generate the report:**
   ```bash
   python3 generate_report.py --out reports/REPORT.md
   ```
5. **Restore baseline SOUL on server** (because the last benchmark run deployed an evolved SOUL):
   ```bash
   scp baseline/SOUL.md root@167.233.122.38:/root/.hermes/SOUL.md
   ssh root@167.233.122.38 'hermes gateway restart'
   ```
6. **Commit + push + open PR.** Use gh on the server (Mac has no gh):
   ```bash
   git add skill-evolution/ .ai/tasks/skill-evolution-r1.md
   git commit -m "skill-evolution R1 for CurationBot: baseline + Direct LLM rewrite + GEPA + SkillOpt-blocked"
   git push -u origin skill-evolution-r1
   ssh root@167.233.122.38 'gh pr create --repo curation-labs/curation-lab-bot \
     --base main --head skill-evolution-r1 \
     --title "skill-evolution R1: CurationBot SOUL.md evolution comparison" \
     --body "<...>"'
   ```

## Open questions for the user post-round-1

- Did either evolved SOUL beat baseline on the eye test, not just on the judge?
- Worth round 2 with a Anthropic key to get GBrain SkillOpt running?
- Worth iterating on the benchmark? Several questions surfaced weakness in the bot's search persistence, not the SOUL — those should be addressed at the GBrain query layer, not the SOUL.
- Apply the same flow to PRReviewer? Different bot, different failure modes, different rubric.

## Cost ledger (this experiment)

| Item | Spend |
| --- | --- |
| Baseline benchmark (10× Kimi via hermes chat) | ~$0.05 |
| Baseline judge (10× Gemini Flash) | ~$0.01 |
| Direct LLM rewrite (Claude Sonnet 4.6 one-shot) | ~$0.04 |
| Direct rewrite benchmark + judge | ~$0.06 |
| GEPA loop (5 iters × ~5 LLM calls × 3 models) | ~$0.50 |
| GEPA benchmark + judge (pending) | ~$0.06 |
| **Estimated round-1 total** | **~$0.72** |

Way under the $20 budget. The blocker was infrastructure, not cost.
