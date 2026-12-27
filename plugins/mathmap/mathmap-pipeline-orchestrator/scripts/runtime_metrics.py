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


def usage_event(*, request_id, provider, stage, input_tokens, output_tokens,
                cached_input_tokens=None, reasoning_output_tokens=None):
    counts = [input_tokens, output_tokens] + [v for v in (cached_input_tokens, reasoning_output_tokens) if v is not None]
    if not request_id or not provider or not stage or any(type(v) is not int or v < 0 for v in counts):
        raise ValueError("Usage requires a provider request ID and nonnegative integer counts")
    if (cached_input_tokens or 0) > input_tokens or (reasoning_output_tokens or 0) > output_tokens:
        raise ValueError("Cached/reasoning counts are subsets of input/output, not extra tokens")
    return {"kind": "usage", "request_id": request_id, "provider": provider, "stage": stage,
             "input_tokens": input_tokens, "output_tokens": output_tokens,
             "cached_input_tokens": cached_input_tokens, "reasoning_output_tokens": reasoning_output_tokens}


def _measured_calls(run_dir, rows):
    receipts = (Path(run_dir) / "runtime/provider-usage").glob("*.json")
    calls = [row for row in rows if row["kind"] == "usage"]
    calls.extend(usage_event(**json.loads(path.read_text())) for path in receipts)
    unique = {}
    for call in calls:
        key = (call["provider"], call["request_id"])
        previous = unique.setdefault(key, call)
        if any(previous.get(k) != v for k, v in call.items() if k != "at"):
            raise ValueError("Conflicting usage for an already recorded provider request")
    return unique


def record_usage(run_dir, **values):
    event = usage_event(**values)
    previous = _measured_calls(run_dir, events(run_dir)).get((event["provider"], event["request_id"]))
    if previous is not None:
        if any(previous.get(k) != v for k, v in event.items()):
            raise ValueError("Conflicting usage for an already recorded provider request")
        return previous
    return append_event(run_dir, event)


def _token_counts(calls):
    def total(key):
        return sum(r[key] for r in calls) if calls and all(r.get(key) is not None for r in calls) else None
    cached = total("cached_input_tokens")
    return {"measured_llm_requests": len(calls), "input_tokens": total("input_tokens"),
            "output_tokens": total("output_tokens"), "cached_input_tokens": cached,
            "uncached_input_tokens": total("input_tokens") - cached if cached is not None else None}


def summarize(run_dir):
    rows = events(run_dir)
    calls = list(_measured_calls(run_dir, rows).values())
    runs = [r for r in rows if r["kind"] == "command"]
    stages = sorted({r["stage"] for r in rows + calls if r.get("stage")})
    by_stage = {}
    for stage in stages:
        commands = [r for r in runs if r.get("stage") == stage]
        usage = [r for r in calls if r["stage"] == stage]
        by_stage[stage] = {"commands": len(commands), **_token_counts(usage),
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
            **_token_counts(calls),
            "total_measured_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in calls) if calls else None,
            "usage_coverage": "reported-requests-only" if calls else "unknown",
            "unmeasured_agent_tokens": "unknown"}
