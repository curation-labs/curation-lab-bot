#!/usr/bin/env python3
"""
Translate skill-evolution/curationbot/benchmark.jsonl → SkillOpt JSONL format.

SkillOpt schema (from gbrain skillopt --bootstrap-from-skill output):
    {
        "task_id": "...",
        "task": "<question>",
        "judge": {
            "kind": "rule",
            "checks": [
                {"op": "tool_called", "arg": "search"},
                {"op": "min_citations", "arg": 1},
                {"op": "regex", "arg": "(?i)(keywords|here)"},
                {"op": "contains", "arg": "<string>"},
            ]
        }
    }

Round 2 strengthens the rule judges beyond what bootstrap-from-skill generated:
- Slack hyperlink format check: `<https?://[^|>\\s]+\\|[^>]+>`
- Topic-specific keyword check (per question)
- Decline-appropriate phrases for negative-result questions
"""

import json
import re
from pathlib import Path


SLACK_HYPERLINK_PATTERN = r"<https?://[^|>\s]+\|[^>]+>"
DECLINE_PHRASES_REGEX = r"(?i)(couldn[']?t find|could not find|no information|don[']?t have|i don[']?t see|not in the workspace|no pages|no entries|not found|no mention|unable to find)"


def translate_one(row: dict) -> dict:
    qid = row["id"]
    question = row["input"]
    expected = row.get("expected", {})

    checks = []

    # Every question should trigger a search tool call
    checks.append({"op": "tool_called", "arg": "search"})

    # Citation expected? Require Slack hyperlink format + min count
    if expected.get("must_cite", False):
        checks.append({"op": "min_citations", "arg": 1})
        checks.append({"op": "regex", "arg": SLACK_HYPERLINK_PATTERN})

    # Topic-specific keyword from expected pages
    pages = expected.get("pages_any_of", [])
    if pages:
        # Build a regex from page slugs (rough proxy for "answer mentions the topic")
        keywords = []
        for p in pages:
            # Take the most distinctive slug fragment
            parts = re.split(r"[-_]", p)
            keywords.extend([w for w in parts if len(w) >= 4])
        if keywords:
            # Keep top 5 distinctive ones
            unique = list(dict.fromkeys(keywords))[:5]
            pattern = "(?i)(" + "|".join(re.escape(w) for w in unique) + ")"
            checks.append({"op": "regex", "arg": pattern})

    # Negative-result question: must decline gracefully, NOT cite
    if expected.get("must_decline", False):
        # Override earlier citation requirement — declines shouldn't fabricate
        checks = [c for c in checks if c["op"] != "min_citations"]
        checks.append({"op": "regex", "arg": DECLINE_PHRASES_REGEX})

    return {
        "task_id": f"curationbot-r2-{qid}",
        "task": question,
        "judge": {"kind": "rule", "checks": checks},
    }


def main() -> int:
    src = Path(__file__).parent.parent.parent / "benchmark.jsonl"
    dst = Path(__file__).parent / "skillopt-benchmark.jsonl"

    rows = [json.loads(l) for l in src.open() if l.strip()]
    translated = [translate_one(r) for r in rows]

    with dst.open("w") as f:
        for t in translated:
            f.write(json.dumps(t) + "\n")

    print(f"Wrote {len(translated)} tasks to {dst}")
    for t in translated:
        n_checks = len(t["judge"]["checks"])
        ops = ", ".join(c["op"] for c in t["judge"]["checks"])
        print(f"  {t['task_id']}: {n_checks} checks ({ops})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
