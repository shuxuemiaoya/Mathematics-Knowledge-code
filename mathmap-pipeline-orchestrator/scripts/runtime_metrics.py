"""Small append-only execution ledger; unavailable model usage stays unknown."""
from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def events(run_dir):
    path = Path(run_dir) / "runtime/events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line] if path.exists() else []


def append_event(run_dir, event):
    path = Path(run_dir) / "runtime/events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"at": datetime.now(timezone.utc).isoformat(), **event}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return event


def record_usage(run_dir, *, request_id, provider, stage, input_tokens, output_tokens,
                 cached_input_tokens=0, reasoning_output_tokens=0):
    counts = [input_tokens, output_tokens, cached_input_tokens, reasoning_output_tokens]
    if not request_id or not provider or any(type(v) is not int or v < 0 for v in counts):
        raise ValueError("Usage requires a provider request ID and nonnegative integer counts")
    if cached_input_tokens > input_tokens or reasoning_output_tokens > output_tokens:
        raise ValueError("Cached/reasoning counts are subsets of input/output, not extra tokens")
    event = {"kind": "usage", "request_id": request_id, "provider": provider, "stage": stage,
             "input_tokens": input_tokens, "output_tokens": output_tokens,
             "cached_input_tokens": cached_input_tokens, "reasoning_output_tokens": reasoning_output_tokens}
    for previous in events(run_dir):
        if previous.get("kind") == "usage" and (previous["provider"], previous["request_id"]) == (provider, request_id):
            if any(previous.get(k) != v for k, v in event.items()):
                raise ValueError("Conflicting usage for an already recorded provider request")
            return previous
    return append_event(run_dir, event)


def summarize(run_dir):
    rows = events(run_dir)
    calls = [r for r in rows if r["kind"] == "usage"]
    runs = [r for r in rows if r["kind"] == "command"]
    stages = sorted({r["stage"] for r in rows if r.get("stage")})
    by_stage = {}
    for stage in stages:
        commands = [r for r in runs if r.get("stage") == stage]
        usage = [r for r in calls if r["stage"] == stage]
        by_stage[stage] = {"commands": len(commands),
                           "active_seconds": round(sum(r["elapsed_seconds"] for r in commands), 3),
                           "measured_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in usage) if usage else None}
    waiting = {}
    waited = 0.0
    for row in rows:
        if row["kind"] == "awaiting_approval":
            waiting[row["step"]] = datetime.fromisoformat(row["at"])
        elif row["kind"] == "approval" and row["step"] in waiting:
            waited += max(0, (datetime.fromisoformat(row["at"]) - waiting.pop(row["step"])).total_seconds())
    waited += sum(max(0, (datetime.now(timezone.utc) - start).total_seconds()) for start in waiting.values())
    return {"commands": len(runs), "active_seconds": round(sum(r["elapsed_seconds"] for r in runs), 3),
            "active_time_coverage": "subprocesses-only", "approval_wait_seconds": round(waited, 3),
            "by_stage": by_stage,
            "output_bytes": sum(r["output_bytes"] for r in runs),
            "cache_hits": sum(r["kind"] == "cache_hit" for r in rows),
            "command_outcomes": dict(Counter(r["outcome"] for r in runs)),
            "measured_llm_requests": len(calls),
            "input_tokens": sum(r["input_tokens"] for r in calls) if calls else None,
            "output_tokens": sum(r["output_tokens"] for r in calls) if calls else None,
            "total_measured_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in calls) if calls else None,
            "cached_input_tokens": sum(r["cached_input_tokens"] for r in calls) if calls else None,
            "usage_coverage": "reported-requests-only" if calls else "unknown",
            "unmeasured_agent_tokens": "unknown"}
