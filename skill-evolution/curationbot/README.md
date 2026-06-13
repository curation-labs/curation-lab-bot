# CurationBot — Skill Evolution Round 1

Reproducible experiment comparing three approaches to evolving CurationBot's `SOUL.md`.

## What's here

```
.
├── README.md                 ← you are here
├── benchmark.jsonl           ← 10 questions × rubric × expected behavior
├── judge.py                  ← hybrid judge: rules + Gemini 2.5 Flash rubric
├── run_benchmark.py          ← runs benchmark via `hermes chat -q` over SSH
├── generate_report.py        ← assembles REPORT.md from all method outputs
├── baseline/
│   ├── SOUL.md               ← frozen copy of pre-experiment SOUL on the server
│   ├── responses.jsonl       ← bot's answers under baseline SOUL
│   └── judged.jsonl          ← per-question judge scores
├── methods/
│   ├── direct-rewrite/       ← one-shot Claude Sonnet 4.6 rewrite based on baseline failures
│   ├── skillopt/             ← gbrain skillopt (BLOCKED — see STATUS.md)
│   └── gepa/                 ← minimal faithful GEPA loop (Pareto frontier + reflective mutation)
└── reports/
    └── REPORT.md             ← final scoreboard + side-by-side Q&A for your verdict
```

## Read the report first

[`reports/REPORT.md`](reports/REPORT.md) is the document you actually want to read. It contains:

1. **Scoreboard** — mean score per method
2. **Per-method section** — evolved SOUL, optimizer reasoning, diff, judge scores
3. **Side-by-side Q&A** — every baseline answer next to every evolved answer, with empty verdict checkboxes per question
4. **Your final verdict** — empty checkboxes at the end to mark what gets shipped

## Reproducing

```bash
# 1. Baseline
python run_benchmark.py --benchmark benchmark.jsonl --out baseline/responses.jsonl --label baseline
OPENROUTER_API_KEY=$(...) python judge.py benchmark.jsonl baseline/responses.jsonl --out baseline/judged.jsonl

# 2. Direct LLM rewrite
OPENROUTER_API_KEY=$(...) python methods/direct-rewrite/rewrite.py \
    --soul baseline/SOUL.md --judged baseline/judged.jsonl --out-dir methods/direct-rewrite
python run_benchmark.py --benchmark benchmark.jsonl --out methods/direct-rewrite/responses.jsonl \
    --label direct-rewrite --soul methods/direct-rewrite/SOUL.md
OPENROUTER_API_KEY=$(...) python judge.py benchmark.jsonl methods/direct-rewrite/responses.jsonl \
    --out methods/direct-rewrite/judged.jsonl

# 3. GBrain SkillOpt — see methods/skillopt/STATUS.md for the blocker

# 4. GEPA
OPENROUTER_API_KEY=$(...) python methods/gepa/gepa_loop.py \
    --soul baseline/SOUL.md --judged baseline/judged.jsonl --benchmark benchmark.jsonl \
    --iterations 5 --batch-size 4 --out methods/gepa/
python run_benchmark.py --benchmark benchmark.jsonl --out methods/gepa/responses.jsonl \
    --label gepa --soul methods/gepa/SOUL.md
OPENROUTER_API_KEY=$(...) python judge.py benchmark.jsonl methods/gepa/responses.jsonl \
    --out methods/gepa/judged.jsonl

# 5. Generate report
python generate_report.py --out reports/REPORT.md
```

## Methodology notes

- **Bot model:** Kimi K2 0905 via OpenRouter (CurationBot's actual model)
- **Optimizer model:** Claude Sonnet 4.6 via OpenRouter (for proposing SOUL edits)
- **Judge model:** Gemini 2.5 Flash via OpenRouter (different family — avoids same-model bias)
- **Benchmark execution:** `hermes chat -q` programmatic, bypasses Slack
- **GBrain coexistence:** `hermes chat -q` runs alongside the live gateway without contention
