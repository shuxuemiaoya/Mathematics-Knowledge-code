#!/usr/bin/env python3
"""Resumable Stage 0-5 pipeline state machine and bounded ReworkTicket manager."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from functools import wraps
from pathlib import Path
from typing import Any

from archive_journal import journal_lock, save
from whw_guard import load_contract


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_file(run_dir: Path) -> Path:
    return run_dir / "state.json"


def _save_state(run_dir: Path, state: dict[str, Any]) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = _state_file(run_dir)
    save(path, state)
    return path


def load_state(run_dir: Path) -> dict[str, Any]:
    path = _state_file(run_dir)
    if not path.is_file():
        raise FileNotFoundError(f"运行状态文件不存在: {path}")
    state = json.loads(path.read_text(encoding="utf-8"))
    if state["status"] == "passed":
        contract = load_contract()
        stages = contract["stages"]
        final = state["stages"][stages[-1]]
        try:
            _check_final_report(state, stages, next(reversed(final["artifacts"]), None),
                                contract["acceptance_policy"]["pass_score_threshold"])
        except ValueError as exc:
            final.update(status="pending", note=str(exc))
            state.update(status="awaiting_final", current_stage=stages[-1])
    return state


def _locked_update(func):
    @wraps(func)
    def update(run_dir, *args, **kwargs):
        with journal_lock(_state_file(run_dir)):
            return func(run_dir, *args, **kwargs)
    return update


@_locked_update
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


def _require_finished_journal(artifact):
    if artifact:
        try:
            journal = json.loads(Path(artifact).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError("归档日志不可读，请先核对归档进度") from exc
        if not isinstance(journal, dict) or not isinstance(journal.get("executed"), list) or (
            journal.get("schema_version") != "1.0" and journal.get("status") != "completed"
        ):
            raise ValueError("归档仍在执行或已撤销，请先核对归档进度")


def _check_final_report(state, stages, artifact, threshold):
    optional = set()
    if state["route"] in {"local-ingest", "whw-audit-organize"}:
        optional.add(stages[1])
    if state["route"] == "whw-audit-organize":
        optional.add(stages[2])
    for prior in stages[:-1]:
        status = state["stages"][prior]["status"]
        if status != "completed" and not (prior in optional and status == "skipped"):
            raise ValueError(f"前序阶段尚未验收：{prior}")
    archive = state["stages"][stages[3]]
    if archive.get("journal"):
        _require_finished_journal(archive["journal"])
    if not artifact:
        raise ValueError("终审待验：请用 --artifact 提供 Gate 3 JSON 报告")
    try:
        report = json.loads(Path(artifact).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"终审待验：无法读取报告 {artifact}") from exc
    if not isinstance(report, dict) or report.get("gate") != "gate3_final":
        raise ValueError("终审待验：报告类型应为 gate3_final")
    target = report.get("target")
    if not isinstance(target, str) or not target or Path(target).resolve() != Path(state["target"]).resolve():
        raise ValueError("终审待验：报告目标与本次归档作用域不一致")
    score = report.get("score")
    if (report.get("passed") is not True or report.get("status") != "passed"
            or type(score) is not int or not threshold <= score <= 100
            or type(report.get("blocking_count")) is not int or report["blocking_count"] != 0
            or report.get("blocking") != []):
        raise ValueError("终审待验：评分或阻塞项未达到验收条件")
    # Timestamps are UTC ISO strings emitted by both the gate and state writer.
    try:
        evaluated = dt.datetime.fromisoformat(report["evaluated_at"].replace("Z", "+00:00"))
        last_change = max(state["created_at"], *(state["stages"][s]["updated_at"] or "" for s in stages[:-1]))
        started = dt.datetime.fromisoformat(last_change.replace("Z", "+00:00"))
        if evaluated < started:
            raise ValueError("报告早于本次运行")
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError("终审待验：需要本轮生成的有效报告") from exc


@_locked_update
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

    if stage == stages[3] and status == "completed" and artifact:
        path = Path(artifact)
        looks_like_journal = path.name == "move-journal.json"
        if not looks_like_journal and path.is_file() and path.suffix == ".json":
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                looks_like_journal = isinstance(data, dict) and "plan_sha256" in data and "executed" in data
            except ValueError:
                pass
        if looks_like_journal:
            _require_finished_journal(path)
            state["stages"][stage]["journal"] = str(path.resolve())
    if stage == stages[-1]:
        if status == "skipped":
            raise ValueError("终审需要有效报告，不能跳过")
        if status == "completed":
            _check_final_report(state, stages, artifact, contract["acceptance_policy"]["pass_score_threshold"])
            artifact = str(Path(artifact).resolve())
    if state["status"] == "passed" and (stage != stages[-1] or status != "completed"):
        state["status"] = "running"
        state["stages"][stages[-1]]["status"] = "pending"

    rec = state["stages"][stage]
    rec["status"] = status
    rec["updated_at"] = _now_iso()
    if artifact:
        if artifact in rec["artifacts"]:
            rec["artifacts"].remove(artifact)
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


@_locked_update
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
        try:
            res = advance_stage(args.run_dir, stage=args.stage, status=args.status, artifact=args.artifact, note=args.note)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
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
