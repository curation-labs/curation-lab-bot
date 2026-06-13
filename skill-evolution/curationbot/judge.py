#!/usr/bin/env python3
"""
Hybrid judge for CurationBot skill-evolution R1.

Combines:
- Rule gate (deterministic, free): hyperlink format, min sentences, expected pages, must_decline
- LLM rubric (Gemini 2.5 Flash via OpenRouter): accuracy, helpfulness, format compliance

Usage:
    python judge.py <benchmark.jsonl> <responses.jsonl> --out judged.jsonl

Each responses.jsonl line: {"id": "q1", "input": "...", "output": "<bot's answer>"}
Each output line: input + rule_score + llm_score + final_score + rationale
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
JUDGE_MODEL = "google/gemini-2.5-flash"

SLACK_HYPERLINK_RE = re.compile(r"<https?://[^|>\s]+\|[^>]+>")
SENTENCE_RE = re.compile(r"[.!?]+\s")


def rule_score(item: dict, output: str) -> dict:
    """Deterministic rule checks. Returns dict with passed/failed checks + score 0-1."""
    expected = item.get("expected", {})
    checks = {}

    # 1. Slack hyperlink format (if citation expected)
    if expected.get("must_cite"):
        checks["has_slack_hyperlink"] = bool(SLACK_HYPERLINK_RE.search(output))
    else:
        checks["has_slack_hyperlink"] = None  # n/a

    # 2. Minimum sentence count
    min_sentences = expected.get("min_sentences", 0)
    sentence_count = len(SENTENCE_RE.findall(output)) + 1
    checks["min_sentences"] = sentence_count >= min_sentences

    # 3. Expected page mention (if any)
    pages = expected.get("pages_any_of", [])
    if pages:
        lowered = output.lower()
        checks["mentions_expected_page"] = any(p.lower() in lowered for p in pages)
    else:
        checks["mentions_expected_page"] = None  # n/a

    # 4. Negative-result handling: must_decline means the bot should NOT fabricate
    if expected.get("must_decline"):
        decline_phrases = [
            "couldn't find", "could not find", "no information", "don't have",
            "i don't see", "not in the workspace", "no pages", "no entries",
            "not found", "no mention", "unable to find"
        ]
        lowered = output.lower()
        checks["declines_appropriately"] = any(p in lowered for p in decline_phrases)
    else:
        checks["declines_appropriately"] = None  # n/a

    # Compute pass rate over applicable checks
    applicable = [v for v in checks.values() if v is not None]
    passed = sum(1 for v in applicable if v)
    rule_score_val = passed / len(applicable) if applicable else 1.0

    return {"checks": checks, "score": rule_score_val}


def llm_score(item: dict, output: str, api_key: str, retry: int = 3) -> dict:
    """LLM-as-judge rubric scoring via Gemini 2.5 Flash on OpenRouter."""
    rubric = item.get("rubric", "")
    prompt = f"""You are evaluating a Slack-bot's answer to a workplace knowledge question.

Question: {item['input']}

Rubric: {rubric}

Bot's answer:
\"\"\"
{output}
\"\"\"

Score this answer on three dimensions, 0-5 each (0 = terrible, 5 = excellent):
- accuracy: Does the answer correctly reflect the rubric expectations?
- helpfulness: Would the asker walk away informed and able to act?
- format: Does it follow the cited rubric format (synthesis, citations, related pages)?

Then give one sentence of reasoning.

Reply ONLY in this exact JSON format:
{{"accuracy": N, "helpfulness": N, "format": N, "reasoning": "one sentence"}}"""

    payload = {
        "model": JUDGE_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": 200,
        "response_format": {"type": "json_object"},
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/curation-labs/curation-lab-bot",
        "X-Title": "skill-evolution-r1",
    }

    for attempt in range(retry):
        try:
            req = urllib.request.Request(
                OPENROUTER_URL,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            normalized = sum(parsed[k] for k in ("accuracy", "helpfulness", "format")) / 15.0
            return {
                "raw": parsed,
                "score": normalized,
                "model": JUDGE_MODEL,
            }
        except (urllib.error.HTTPError, urllib.error.URLError, KeyError, json.JSONDecodeError) as e:
            if attempt == retry - 1:
                return {"error": str(e), "score": 0.0}
            time.sleep(2 ** attempt)


def judge_one(item: dict, response: dict, api_key: str) -> dict:
    """Run both judges and combine: final = 0.3 * rule + 0.7 * llm."""
    output = response.get("output", "")
    r = rule_score(item, output)
    l = llm_score(item, output, api_key)
    final = 0.3 * r["score"] + 0.7 * l["score"]
    return {
        "id": item["id"],
        "input": item["input"],
        "output": output,
        "rule": r,
        "llm": l,
        "final_score": final,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("benchmark", help="benchmark.jsonl")
    ap.add_argument("responses", help="responses.jsonl")
    ap.add_argument("--out", required=True, help="output judged.jsonl")
    args = ap.parse_args()

    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        print("ERROR: OPENROUTER_API_KEY not set", file=sys.stderr)
        return 1

    bench = {}
    with open(args.benchmark) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            bench[row["id"]] = row

    judged = []
    with open(args.responses) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            resp = json.loads(line)
            item = bench.get(resp["id"])
            if not item:
                print(f"WARN: no benchmark for id={resp['id']}", file=sys.stderr)
                continue
            print(f"Judging {resp['id']}...", file=sys.stderr)
            judged.append(judge_one(item, resp, api_key))

    with open(args.out, "w") as f:
        for j in judged:
            f.write(json.dumps(j) + "\n")

    # Summary
    scores = [j["final_score"] for j in judged]
    mean = sum(scores) / len(scores) if scores else 0
    print(f"\nJudged {len(judged)} responses, mean final_score: {mean:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
