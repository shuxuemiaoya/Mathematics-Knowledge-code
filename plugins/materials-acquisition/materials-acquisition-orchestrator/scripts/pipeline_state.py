#!/usr/bin/env python3
"""Resumable Stage 0-5 pipeline state machine and bounded ReworkTicket manager."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

from whw_guard import load_contract


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_file(run_dir: Path) -> Path:
    return run_dir / "state.json"


def _save_state(run_dir: Path, state: dict[str, Any]) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = _state_file(run_dir)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def load_state(run_dir: Path) -> dict[str, Any]:
    path = _state_file(run_dir)
    if not path.is_file():
        raise FileNotFoundError(f"运行状态文件不存在: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def init_run(
    run_dir: Path,
    route: str,
    source: str,
    target: str,
    note: str = "",
) -> dict[str, Any]:
    contract = load_contract()
    stages = contract["stages"]
    max_rework = int(contract["acceptance_policy"]["max_rework_rounds"])

    stage_records = {
        st: {"status": "pending", "updated_at": None, "artifacts": [], "rework_rounds": 0}
        for st in stages
    }
    stage_records[stages[0]]["status"] = "completed"
    stage_records[stages[0]]["updated_at"] = _now_iso()

    state: dict[str, Any] = {
        "schema_version": "1.0",
        "run_id": run_dir.name,
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "status": "running",
        "route": route,
        "source": source,
        "target": target,
        "note": note,
        "max_rework_rounds": max_rework,
        "current_stage": stages[1] if len(stages) > 1 else stages[0],
        "stages": stage_records,
        "rework_tickets": [],
    }
    _save_state(run_dir, state)
    return state


def advance_stage(
    run_dir: Path,
    stage: str,
    status: str = "completed",
    artifact: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    contract = load_contract()
    stages = contract["stages"]
    state = load_state(run_dir)

    if stage not in state["stages"]:
        raise ValueError(f"未知阶段: {stage}（允许: {', '.join(stages)}）")
    if status not in ("completed", "skipped", "in_progress"):
        raise ValueError(f"不支持的推进状态: {status}")

    rec = state["stages"][stage]
    rec["status"] = status
    rec["updated_at"] = _now_iso()
    if artifact and artifact not in rec["artifacts"]:
        rec["artifacts"].append(artifact)
    if note:
        rec["note"] = note

    if status in ("completed", "skipped"):
        idx = stages.index(stage)
        if idx + 1 < len(stages):
            state["current_stage"] = stages[idx + 1]
        else:
            state["current_stage"] = stage
            state["status"] = "passed"
    else:
        state["current_stage"] = stage

    state["updated_at"] = _now_iso()
    _save_state(run_dir, state)
    return state


def reject_stage(
    run_dir: Path,
    stage: str,
    agent: str,
    reason: str,
    scope: str,
    criteria: str,
) -> dict[str, Any]:
    state = load_state(run_dir)
    if stage not in state["stages"]:
        raise ValueError(f"未知阶段: {stage}")

    rec = state["stages"][stage]
    rec["rework_rounds"] = int(rec.get("rework_rounds", 0)) + 1
    round_num = rec["rework_rounds"]
    max_rounds = int(state.get("max_rework_rounds", 3))
    escalated = round_num > max_rounds

    ticket_id = f"RT-{len(state['rework_tickets']) + 1:03d}"
    ticket = {
        "ticket_id": ticket_id,
        "stage": stage,
        "target_agent": agent,
        "round": round_num,
        "max_rounds": max_rounds,
        "escalated": escalated,
        "reason": reason,
        "scope": scope,
        "acceptance_criteria": criteria,
        "created_at": _now_iso(),
    }
    state["rework_tickets"].append(ticket)
    rec["status"] = "escalated" if escalated else "rejected"
    rec["updated_at"] = _now_iso()
    state["current_stage"] = stage
    state["status"] = "escalated" if escalated else "rework_required"
    state["updated_at"] = _now_iso()

    _save_state(run_dir, state)
    ticket_file = run_dir / f"rework-{ticket_id.lower()}.json"
    ticket_file.write_text(json.dumps(ticket, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ticket


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="资料获取与整理总控状态机")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="初始化新运行状态")
    p_init.add_argument("run_dir", type=Path)
    p_init.add_argument("--route", required=True)
    p_init.add_argument("--source", required=True)
    p_init.add_argument("--target", required=True)
    p_init.add_argument("--note", default="")

    p_status = sub.add_parser("status", help="查看当前运行状态")
    p_status.add_argument("run_dir", type=Path)

    p_adv = sub.add_parser("advance", help="推进指定阶段状态")
    p_adv.add_argument("run_dir", type=Path)
    p_adv.add_argument("--stage", required=True)
    p_adv.add_argument("--status", default="completed", choices=("completed", "skipped", "in_progress"))
    p_adv.add_argument("--artifact", default=None)
    p_adv.add_argument("--note", default="")

    p_rej = sub.add_parser("reject", help="门禁不通过，签发 ReworkTicket 打回子 Agent")
    p_rej.add_argument("run_dir", type=Path)
    p_rej.add_argument("--stage", required=True)
    p_rej.add_argument("--agent", required=True)
    p_rej.add_argument("--reason", required=True)
    p_rej.add_argument("--scope", required=True)
    p_rej.add_argument("--criteria", required=True)

    args = parser.parse_args(argv)
    if args.cmd == "init":
        res = init_run(args.run_dir, route=args.route, source=args.source, target=args.target, note=args.note)
    elif args.cmd == "status":
        res = load_state(args.run_dir)
    elif args.cmd == "advance":
        res = advance_stage(args.run_dir, stage=args.stage, status=args.status, artifact=args.artifact, note=args.note)
    elif args.cmd == "reject":
        res = reject_stage(
            args.run_dir,
            stage=args.stage,
            agent=args.agent,
            reason=args.reason,
            scope=args.scope,
            criteria=args.criteria,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 2 if res["escalated"] else 0
    else:
        return 1

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
