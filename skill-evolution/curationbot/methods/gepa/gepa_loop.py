#!/usr/bin/env python3
"""
Minimal faithful GEPA implementation for CurationBot SOUL.md.

Implements the three pillars from arXiv:2507.19457:
1. Genetic mutation — Claude proposes new SOULs based on failing cases.
2. Reflective trace analysis — Mutation prompt includes per-case judge reasoning.
3. Pareto-frontier selection — Candidate is kept if it wins on ≥1 instance.

Cycle: pick parent from frontier → reflect → mutate → evaluate → maybe add to frontier.

Usage:
    python gepa_loop.py \
        --soul ../../baseline/SOUL.md \
        --judged ../../baseline/judged.jsonl \
        --benchmark ../../benchmark.jsonl \
        --iterations 5 \
        --batch-size 4 \
        --out methods/gepa/
"""

import argparse
import json
import os
import random
import sys
import time
import urllib.request
from pathlib import Path
from typing import Optional, List, Tuple


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPTIMIZER_MODEL = "anthropic/claude-sonnet-4.6"
JUDGE_MODEL = "google/gemini-2.5-flash"
TARGET_MODEL = "moonshotai/kimi-k2-0905"  # match CurationBot's actual model


def chat(model: str, prompt: str, system: Optional[str] = None, api_key: str = "", temperature: float = 0.7, max_tokens: int = 2000) -> str:
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})
    payload = {"model": model, "messages": msgs, "temperature": temperature, "max_tokens": max_tokens}
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/curation-labs/curation-lab-bot",
        "X-Title": "skill-evolution-r1-gepa",
    }
    req = urllib.request.Request(
        OPENROUTER_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return body["choices"][0]["message"]["content"]


def run_target(soul: str, question: str, api_key: str) -> str:
    """Approximation: run the candidate SOUL through the same target model the bot uses.
    Note: this is in-vacuum (no GBrain tools). Real CurationBot has tool access.
    This matches GEPA's optimization style — reflect on the SOUL's instruction quality,
    not on retrieval correctness.
    """
    return chat(TARGET_MODEL, question, system=soul, api_key=api_key, temperature=0.3, max_tokens=600)


def judge_one(item: dict, output: str, api_key: str) -> dict:
    """Hybrid judge: rule gate + Gemini Flash rubric (lifted from judge.py)."""
    import re
    SLACK_HYPERLINK_RE = re.compile(r"<https?://[^|>\s]+\|[^>]+>")
    SENTENCE_RE = re.compile(r"[.!?]+\s")

    expected = item.get("expected", {})
    checks = {}
    if expected.get("must_cite"):
        checks["has_slack_hyperlink"] = bool(SLACK_HYPERLINK_RE.search(output))
    else:
        checks["has_slack_hyperlink"] = None
    min_s = expected.get("min_sentences", 0)
    checks["min_sentences"] = (len(SENTENCE_RE.findall(output)) + 1) >= min_s
    pages = expected.get("pages_any_of", [])
    if pages:
        checks["mentions_expected_page"] = any(p.lower() in output.lower() for p in pages)
    else:
        checks["mentions_expected_page"] = None
    if expected.get("must_decline"):
        decline_phrases = ["couldn't find", "could not find", "no information", "don't have", "not in the workspace", "no pages", "not found", "no mention"]
        checks["declines_appropriately"] = any(p in output.lower() for p in decline_phrases)
    else:
        checks["declines_appropriately"] = None
    applicable = [v for v in checks.values() if v is not None]
    rule_score = sum(1 for v in applicable if v) / len(applicable) if applicable else 1.0

    # LLM rubric
    rubric = item.get("rubric", "")
    prompt = f'Question: {item["input"]}\nRubric: {rubric}\nBot output:\n"""\n{output}\n"""\nScore 0-5 each: accuracy, helpfulness, format. Reply ONLY: {{"accuracy": N, "helpfulness": N, "format": N, "reasoning": "1 sentence"}}'
    try:
        raw = chat(JUDGE_MODEL, prompt, api_key=api_key, temperature=0, max_tokens=200)
        parsed = json.loads(raw)
        llm_score = sum(parsed[k] for k in ("accuracy", "helpfulness", "format")) / 15.0
        reasoning = parsed.get("reasoning", "")
    except Exception as e:
        llm_score = 0.0
        reasoning = f"judge error: {e}"

    final = 0.3 * rule_score + 0.7 * llm_score
    return {"rule_score": rule_score, "llm_score": llm_score, "final_score": final, "reasoning": reasoning, "checks": checks}


def evaluate_candidate(soul: str, batch: List[dict], api_key: str) -> List[dict]:
    """Run candidate SOUL over a benchmark batch. Returns per-task results."""
    results = []
    for item in batch:
        out = run_target(soul, item["input"], api_key)
        j = judge_one(item, out, api_key)
        results.append({"id": item["id"], "output": out, **j})
    return results


def pareto_dominated(new_results: List[dict], existing_results: List[List[dict]]) -> bool:
    """A new candidate is Pareto-dominated if for every existing candidate, there exists
    another that scores >= on all tasks AND > on at least one. We keep candidates that
    win on at least one task vs every other — i.e., they're on the frontier."""
    if not existing_results:
        return False
    new_scores = {r["id"]: r["final_score"] for r in new_results}
    for existing in existing_results:
        existing_scores = {r["id"]: r["final_score"] for r in existing}
        if all(existing_scores.get(k, 0) >= v for k, v in new_scores.items()) and \
           any(existing_scores.get(k, 0) > v for k, v in new_scores.items()):
            return True
    return False


def build_mutation_prompt(parent_soul: str, parent_results: List[dict], benchmark: List[dict]) -> str:
    by_id = {r["id"]: r for r in parent_results}
    worst = sorted(parent_results, key=lambda r: r["final_score"])[:3]

    def case_block(r: dict) -> str:
        item = next(b for b in benchmark if b["id"] == r["id"])
        failed = [k for k, v in r["checks"].items() if v is False]
        return (
            f"\n---\nID: {r['id']}\n"
            f"Question: {item['input']}\n"
            f"Rubric: {item.get('rubric', '')}\n"
            f"Bot output (truncated): {r['output'][:500]}...\n"
            f"Rule failures: {failed}\n"
            f"Judge reasoning: {r['reasoning']}\n"
            f"Score: {r['final_score']:.2f}\n"
        )

    return f"""You are GEPA, optimizing a Slack bot's system prompt (SOUL.md) via reflective evolution.

The bot is CurationBot — it answers questions about a Notion workspace using GBrain MCP tools. Its outputs go to Slack. Citations must use Slack hyperlink format: `<https://notion-url|Page Title>`.

# Current SOUL.md (candidate to evolve)

```
{parent_soul}
```

# Three failing cases on the current SOUL (read the judge reasoning carefully)

{''.join(case_block(r) for r in worst)}

# Your task

Propose ONE new SOUL.md that targets these specific failure modes. Constraints:
- Stay concise (~30-60 lines).
- Be CONCRETE — specify HOW (with examples) and WHEN, not just WHAT.
- Don't lose the parts that handle direct topic questions well.
- This is a mutation step, not a full rewrite. Make focused edits.

# Output format — STRICT

Reply with TWO fenced code blocks, in this order:

```reasoning
2-3 sentences: which failure modes you targeted and what concrete edits you propose.
```

```soul
[The new SOUL.md content. No backticks inside, no header explanations.]
```
"""


def parse_reply(reply: str) -> Tuple[str, str]:
    import re
    rm = re.search(r"```reasoning\s*\n(.*?)\n```", reply, re.DOTALL)
    sm = re.search(r"```soul\s*\n(.*?)\n```", reply, re.DOTALL)
    if not rm or not sm:
        raise ValueError(f"parse failure:\n{reply}")
    return rm.group(1).strip(), sm.group(1).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--soul", required=True)
    ap.add_argument("--judged", required=True, help="Baseline judged.jsonl — used to seed initial scores")
    ap.add_argument("--benchmark", required=True)
    ap.add_argument("--iterations", type=int, default=5)
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        print("ERROR: OPENROUTER_API_KEY not set", file=sys.stderr)
        return 1

    rng = random.Random(42)

    baseline_soul = Path(args.soul).read_text()
    with open(args.benchmark) as f:
        benchmark = [json.loads(l) for l in f if l.strip()]

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "gepa_trace.jsonl"
    log = log_path.open("w")

    print(f"==> Evaluating baseline (gen 0)...", file=sys.stderr)
    gen0 = evaluate_candidate(baseline_soul, benchmark, api_key)
    gen0_mean = sum(r["final_score"] for r in gen0) / len(gen0)
    print(f"    Baseline mean: {gen0_mean:.3f}", file=sys.stderr)
    log.write(json.dumps({"gen": 0, "kind": "baseline", "mean_score": gen0_mean, "soul_chars": len(baseline_soul)}) + "\n")
    log.flush()

    # Pareto frontier: list of (soul, per_task_results, mean_score, reasoning)
    frontier = [(baseline_soul, gen0, gen0_mean, "baseline")]

    for it in range(1, args.iterations + 1):
        parent_soul, parent_results, parent_mean, _ = rng.choice(frontier)
        print(f"\n==> Iter {it}: mutating parent (mean={parent_mean:.3f})", file=sys.stderr)
        try:
            reply = chat(OPTIMIZER_MODEL, build_mutation_prompt(parent_soul, parent_results, benchmark), api_key=api_key, temperature=0.7, max_tokens=3000)
            reasoning, new_soul = parse_reply(reply)
        except Exception as e:
            print(f"    Mutation failed: {e}", file=sys.stderr)
            log.write(json.dumps({"gen": it, "kind": "mutation_error", "error": str(e)}) + "\n")
            log.flush()
            continue

        batch_ids = rng.sample(range(len(benchmark)), min(args.batch_size, len(benchmark)))
        batch = [benchmark[i] for i in batch_ids]
        new_results_partial = evaluate_candidate(new_soul, batch, api_key)
        partial_mean = sum(r["final_score"] for r in new_results_partial) / len(new_results_partial)
        print(f"    Partial mean on {len(batch)} tasks: {partial_mean:.3f}", file=sys.stderr)

        # Promising? Full evaluate.
        if partial_mean >= parent_mean - 0.1:
            new_results = evaluate_candidate(new_soul, benchmark, api_key)
            new_mean = sum(r["final_score"] for r in new_results) / len(new_results)
            existing = [f[1] for f in frontier]
            dominated = pareto_dominated(new_results, existing)
            print(f"    Full mean: {new_mean:.3f}, dominated={dominated}", file=sys.stderr)
            if not dominated:
                frontier.append((new_soul, new_results, new_mean, reasoning))
                log.write(json.dumps({"gen": it, "kind": "added", "mean_score": new_mean, "reasoning": reasoning, "soul_chars": len(new_soul)}) + "\n")
            else:
                log.write(json.dumps({"gen": it, "kind": "dominated", "mean_score": new_mean, "reasoning": reasoning, "soul_chars": len(new_soul)}) + "\n")
        else:
            log.write(json.dumps({"gen": it, "kind": "skipped_low_partial", "partial_mean": partial_mean, "reasoning": reasoning, "soul_chars": len(new_soul)}) + "\n")
        log.flush()

    log.close()

    # Pick best (highest mean) from frontier
    best = max(frontier, key=lambda f: f[2])
    print(f"\n==> Best SOUL: mean={best[2]:.3f} (vs baseline {gen0_mean:.3f}, delta {best[2] - gen0_mean:+.3f})", file=sys.stderr)
    (out_dir / "SOUL.md").write_text(best[0] + "\n")
    (out_dir / "reasoning.md").write_text(f"# GEPA — best candidate reasoning\n\nMutation reasoning: {best[3]}\n\nMean score: {best[2]:.3f}\nDelta vs baseline: {best[2] - gen0_mean:+.3f}\n")
    summary = {
        "baseline_mean": gen0_mean,
        "best_mean": best[2],
        "delta": best[2] - gen0_mean,
        "frontier_size": len(frontier),
        "iterations": args.iterations,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\n==> Wrote {out_dir}/SOUL.md, reasoning.md, summary.json, gepa_trace.jsonl", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
