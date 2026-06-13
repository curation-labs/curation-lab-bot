#!/usr/bin/env python3
"""
Run the CurationBot benchmark against whatever SOUL.md is currently active on the server.

Usage:
    python run_benchmark.py --benchmark benchmark.jsonl --out responses.jsonl --label baseline

Optionally deploys a SOUL.md to the server before running:
    python run_benchmark.py --soul methods/direct-rewrite/SOUL.md --label direct-rewrite --benchmark benchmark.jsonl --out methods/direct-rewrite/responses.jsonl

Each output line: {"id": "q1", "label": "baseline", "input": "...", "output": "<bot response>", "elapsed_s": 12.3}
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


SERVER = "root@167.233.122.38"


def ssh_run(remote_cmd: str, timeout: int = 180) -> tuple[int, str, str]:
    """Run a command on the server. Returns (returncode, stdout, stderr)."""
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", SERVER, remote_cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def scp_to_server(local_path: str, remote_path: str) -> None:
    """Copy a local file to the server."""
    subprocess.run(
        ["scp", "-q", local_path, f"{SERVER}:{remote_path}"],
        check=True,
    )


def deploy_soul(soul_path: str) -> None:
    """Deploy a SOUL.md to ~/.hermes/SOUL.md and restart the gateway."""
    scp_to_server(soul_path, "/root/.hermes/SOUL.md")
    print(f"  ↳ Deployed {soul_path} → /root/.hermes/SOUL.md, restarting gateway...", file=sys.stderr)
    code, _, _ = ssh_run("hermes gateway restart 2>&1 | tail -1")
    if code != 0:
        print("  ⚠ Gateway restart failed (continuing)", file=sys.stderr)
    time.sleep(8)  # let it reconnect to Slack


def strip_session_header(out: str) -> str:
    """hermes chat -q -Q prefixes a 'session_id:' line; strip it."""
    lines = out.splitlines()
    if lines and lines[0].startswith("session_id:"):
        lines = lines[1:]
    # Drop leading blank line if present
    while lines and not lines[0].strip():
        lines = lines[1:]
    return "\n".join(lines).strip()


def query_bot(prompt: str, timeout: int = 180) -> tuple[str, float]:
    """Run `hermes chat -q ... -Q` on the server, return (response, elapsed_s)."""
    # Shell-escape the prompt
    escaped = prompt.replace("'", "'\"'\"'")
    cmd = f"hermes chat -q '{escaped}' -Q 2>/dev/null"
    t0 = time.monotonic()
    code, stdout, stderr = ssh_run(cmd, timeout=timeout)
    elapsed = time.monotonic() - t0
    if code != 0:
        return f"[ERROR: returncode={code} stderr={stderr.strip()}]", elapsed
    return strip_session_header(stdout), elapsed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--benchmark", required=True, help="benchmark.jsonl path")
    ap.add_argument("--out", required=True, help="output responses.jsonl path")
    ap.add_argument("--label", required=True, help="label this run (baseline, direct-rewrite, skillopt, gepa)")
    ap.add_argument("--soul", help="Optional: deploy this SOUL.md before running")
    ap.add_argument("--timeout", type=int, default=300, help="Per-query timeout seconds")
    ap.add_argument("--resume", action="store_true", help="Skip ids already present in --out file (append mode)")
    args = ap.parse_args()

    if args.soul:
        print(f"==> Deploying SOUL: {args.soul}", file=sys.stderr)
        deploy_soul(args.soul)

    benchmark = []
    with open(args.benchmark) as f:
        for line in f:
            line = line.strip()
            if line:
                benchmark.append(json.loads(line))

    print(f"==> Running {len(benchmark)} questions (label={args.label})", file=sys.stderr)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    done_ids: set[str] = set()
    if args.resume and out_path.exists():
        with out_path.open() as f:
            for line in f:
                line = line.strip()
                if line:
                    done_ids.add(json.loads(line)["id"])
        if done_ids:
            print(f"==> Resume: {len(done_ids)} ids already done — skipping {sorted(done_ids)}", file=sys.stderr)

    mode = "a" if args.resume else "w"
    with out_path.open(mode) as fout:
        for i, item in enumerate(benchmark, 1):
            if item["id"] in done_ids:
                continue
            print(f"  [{i}/{len(benchmark)}] {item['id']}: {item['input'][:60]}...", file=sys.stderr)
            response, elapsed = query_bot(item["input"], timeout=args.timeout)
            row = {
                "id": item["id"],
                "label": args.label,
                "input": item["input"],
                "output": response,
                "elapsed_s": round(elapsed, 2),
            }
            fout.write(json.dumps(row) + "\n")
            fout.flush()
            print(f"      ↳ {elapsed:.1f}s, {len(response)} chars", file=sys.stderr)

    print(f"\n==> Wrote {len(benchmark)} responses to {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
