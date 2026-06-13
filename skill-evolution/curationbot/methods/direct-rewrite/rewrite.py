#!/usr/bin/env python3
"""
Method 1 — Direct LLM rewrite of SOUL.md.

Feeds the current SOUL + 3 worst-scoring baseline cases (with rubric, output, judge reasoning)
to Claude Sonnet 4.6 via OpenRouter. Asks for a SINGLE rewritten SOUL.md that addresses
the failures without losing what works on the high-scorers.

Writes:
  - SOUL.md          (the evolved version)
  - reasoning.md     (Claude's plain-English explanation of what changed and why)
"""

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
REWRITER_MODEL = "anthropic/claude-sonnet-4.6"


def truncate(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + "...[truncated]"


def build_prompt(soul: str, judged: list[dict]) -> str:
    judged_sorted = sorted(judged, key=lambda r: r["final_score"])
    worst3 = judged_sorted[:3]
    best3 = judged_sorted[-3:]

    def case_block(r: dict) -> str:
        reasoning = r["llm"].get("raw", {}).get("reasoning", "no reasoning")
        failed_checks = [k for k, v in r["rule"]["checks"].items() if v is False]
        return f"""---
ID: {r['id']}
Question: {r['input']}
Bot output: {truncate(r['output'], 800)}
Rule checks that FAILED: {failed_checks}
LLM judge reasoning: {reasoning}
Final score: {r['final_score']:.2f} / 1.00
"""

    return f"""You are a careful prompt engineer optimizing a system prompt (SOUL.md) for a Slack bot called CurationBot.

The bot answers questions about a company's Notion workspace. It has GBrain MCP tools for searching pages, and is supposed to cite Notion pages it pulls from. Its outputs go to Slack, so it must use Slack markdown syntax — specifically, citations must use the form `<https://notion-url|Page Title>` (Slack's hyperlink format), NOT plain markdown links or just bare page titles.

# Current SOUL.md

```
{soul}
```

# Worst-scoring benchmark cases (where the bot fails)

{''.join(case_block(r) for r in worst3)}

# Best-scoring benchmark cases (preserve what works here)

{''.join(case_block(r) for r in best3)}

# Your task

Write an IMPROVED SOUL.md that:

1. **Fixes the failure modes** visible in the worst cases above. Do NOT add unrelated features.
2. **Does NOT regress** on the behavior in the best cases.
3. **Stays concise.** A SOUL.md over ~50 lines tends to dilute attention.
4. **Is concrete.** Instead of "always cite", say HOW (e.g., `<url|title>` format) and WHEN.
5. **Handles negative results gracefully** — if no info found, the bot must reply with a short declination AND suggest who on the team to ask, not silence.

# Output format

Reply with EXACTLY two sections, both inside fenced code blocks:

```reasoning
[2-4 paragraphs of plain English explaining: what failure modes you identified, what edits address each, what you intentionally kept, and what tradeoffs you're accepting]
```

```soul
[The complete new SOUL.md content. No backticks inside. No explanations — just the SOUL text.]
```
"""


def call_rewriter(prompt: str, api_key: str) -> str:
    payload = {
        "model": REWRITER_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": 4000,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/curation-labs/curation-lab-bot",
        "X-Title": "skill-evolution-r1-direct-rewrite",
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


def parse_reply(reply: str) -> tuple[str, str]:
    """Extract the ```reasoning``` and ```soul``` fenced blocks."""
    import re
    reasoning_m = re.search(r"```reasoning\s*\n(.*?)\n```", reply, re.DOTALL)
    soul_m = re.search(r"```soul\s*\n(.*?)\n```", reply, re.DOTALL)
    if not reasoning_m or not soul_m:
        raise ValueError(f"Failed to parse reply:\n{reply}")
    return reasoning_m.group(1).strip(), soul_m.group(1).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--soul", required=True, help="Current SOUL.md path")
    ap.add_argument("--judged", required=True, help="baseline judged.jsonl")
    ap.add_argument("--out-dir", required=True, help="Where to write new SOUL.md + reasoning.md")
    args = ap.parse_args()

    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        print("ERROR: OPENROUTER_API_KEY not set", file=sys.stderr)
        return 1

    soul = Path(args.soul).read_text()
    with open(args.judged) as f:
        judged = [json.loads(l) for l in f if l.strip()]

    prompt = build_prompt(soul, judged)
    print(f"==> Prompting {REWRITER_MODEL} (~{len(prompt)} chars)", file=sys.stderr)
    reply = call_rewriter(prompt, api_key)
    print(f"==> Got reply ({len(reply)} chars)", file=sys.stderr)

    reasoning, new_soul = parse_reply(reply)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "SOUL.md").write_text(new_soul + "\n")
    (out_dir / "reasoning.md").write_text(f"# Direct LLM rewrite — reasoning\n\nModel: {REWRITER_MODEL}\n\n{reasoning}\n")
    (out_dir / "raw_reply.md").write_text(reply)

    print(f"\n==> Wrote {out_dir}/SOUL.md, reasoning.md, raw_reply.md", file=sys.stderr)
    print(f"\nNew SOUL ({len(new_soul.splitlines())} lines):\n{'-'*60}\n{new_soul}\n{'-'*60}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
