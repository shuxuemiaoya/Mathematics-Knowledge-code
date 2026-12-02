#!/usr/bin/env python3
"""Stateful pipeline ledger and bounded ReworkTicket manager for mathmap-pipeline-orchestrator."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STAGES = (
    "stage0_triage",
    "stage1_upstream_cut",
    "stage2_gate1_chunks",
    "stage3_linker_import",
    "stage4_gate2_linker",
    "stage5_curator_govern",
    "stage6_gate3_final",
    "stage7_optional_beautify",
    "stage8_github_publish",
)
CORE_STAGES = STAGES[:7]
MAX_REWORK_ROUNDS = 3


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".orch-tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def _state_path(run_dir: Path) -> Path:
    return run_dir.expanduser().resolve() / "state.json"


def init_run(
    run_dir: Path,
    *,
    source: str,
    route: str,
    target_vault: str,
    max_rework_rounds: int = MAX_REWORK_ROUNDS,
) -> dict[str, Any]:
    run_dir = run_dir.expanduser().resolve()
    sp = _state_path(run_dir)
    if sp.is_file():
        raise FileExistsError(f"Run state already exists: {sp}")
    stages_map = {s: {"status": "pending", "artifact": None, "rework_rounds": 0} for s in CORE_STAGES}
    # Agent 5 (mathmap-beautifier-agent) is disabled by default; only activated after Gate 3 upon user confirmation.
    stages_map["stage7_optional_beautify"] = {
        "status": "disabled_by_default",
        "enabled": False,
        "theme": None,
        "artifact": None,
        "rework_rounds": 0,
    }
    # Stage 8 prompts user after Stage 7 to auto-commit, push to GitHub, and sync 工作记录.md.
    stages_map["stage8_github_publish"] = {
        "status": "awaiting_user_confirmation",
        "enabled": False,
        "remote": "origin",
        "branch": "main",
        "artifact": None,
        "rework_rounds": 0,
    }
    state = {
        "schema_version": "orchestrator-state/v1",
        "run_dir": str(run_dir),
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "status": "active",
        "source": source,
        "route": route,
        "target_vault": target_vault,
        "max_rework_rounds": max_rework_rounds,
        "beautifier_enabled": False,
        "stages": stages_map,
        "rework_tickets": [],
        "adaptation_proposals": [],
    }
    _atomic_write_json(sp, state)
    return state


def load_state(run_dir: Path) -> dict[str, Any]:
    return json.loads(_state_path(run_dir).read_text(encoding="utf-8"))


def advance_stage(run_dir: Path, stage: str, *, artifact: str | None = None, summary: dict[str, Any] | None = None) -> dict[str, Any]:
    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")
    state = load_state(run_dir)
    state["stages"][stage]["status"] = "passed"
    state["stages"][stage]["artifact"] = artifact
    state["stages"][stage]["completed_at"] = _now_iso()
    if summary is not None:
        state["stages"][stage]["summary"] = summary
    if all(state["stages"][s]["status"] == "passed" for s in CORE_STAGES):
        opt = state["stages"].get("stage7_optional_beautify", {})
        if opt.get("enabled") and opt.get("status") != "passed":
            state["status"] = "awaiting_optional_beautification"
        elif opt.get("status") == "disabled_by_default":
            state["status"] = "completed_prompt_beautify"
        else:
            state["status"] = "completed"
    state["updated_at"] = _now_iso()
    _atomic_write_json(_state_path(run_dir), state)
    return state


def configure_optional_beautify(
    run_dir: Path,
    *,
    enabled: bool,
    theme: str | None = None,
) -> dict[str, Any]:
    """Record user's explicit post-Gate-3 decision for Agent 5 (mathmap-beautifier-agent)."""
    state = load_state(run_dir)
    state["beautifier_enabled"] = bool(enabled)
    opt = state["stages"].setdefault(
        "stage7_optional_beautify",
        {"status": "disabled_by_default", "enabled": False, "theme": None, "artifact": None, "rework_rounds": 0},
    )
    opt["enabled"] = bool(enabled)
    opt["decided_at"] = _now_iso()
    if enabled:
        opt["theme"] = theme or "minimal-callout"
        opt["status"] = "pending"
        state["status"] = "awaiting_optional_beautification"
    else:
        opt["status"] = "skipped_by_user"
        if all(state["stages"][s]["status"] == "passed" for s in CORE_STAGES):
            state["status"] = "completed"
    state["updated_at"] = _now_iso()
    _atomic_write_json(_state_path(run_dir), state)
    return state


def configure_github_publish(
    run_dir: Path,
    *,
    enabled: bool,
    remote: str = "origin",
    branch: str = "main",
    artifact: str | None = None,
) -> dict[str, Any]:
    """Record user's post-Gate-3 decision for Stage 8 automatic GitHub publish & worklog sync."""
    state = load_state(run_dir)
    pub = state["stages"].setdefault(
        "stage8_github_publish",
        {"status": "awaiting_user_confirmation", "enabled": False, "remote": remote, "branch": branch, "artifact": None, "rework_rounds": 0},
    )
    pub["enabled"] = bool(enabled)
    pub["remote"] = remote
    pub["branch"] = branch
    pub["decided_at"] = _now_iso()
    if artifact is not None:
        pub["artifact"] = artifact
    if enabled:
        pub["status"] = "passed" if artifact else "pending"
        state["status"] = "completed" if pub["status"] == "passed" else "awaiting_github_publish"
    else:
        pub["status"] = "skipped_by_user"
        if all(state["stages"][s]["status"] == "passed" for s in CORE_STAGES):
            state["status"] = "completed"
    state["updated_at"] = _now_iso()
    _atomic_write_json(_state_path(run_dir), state)
    return state


def reject_stage(
    run_dir: Path,
    stage: str,
    *,
    target_agent: str,
    reason: str,
    failed_scope: str,
    acceptance_criteria: list[str],
    root_cause_type: str = "execution-error",
) -> dict[str, Any]:
    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")
    if root_cause_type not in {"execution-error", "per-book-config-gap", "subagent-core-gap"}:
        raise ValueError(f"Invalid root_cause_type: {root_cause_type}")

    state = load_state(run_dir)
    rec = state["stages"][stage]
    rec["rework_rounds"] = int(rec.get("rework_rounds", 0)) + 1
    round_num = rec["rework_rounds"]
    escalated = round_num > int(state.get("max_rework_rounds", MAX_REWORK_ROUNDS))
    rec["status"] = "escalated_to_user" if escalated else "rework_required"

    ticket_id = f"rework-{len(state['rework_tickets']) + 1:03d}"
    ticket = {
        "ticket_id": ticket_id,
        "created_at": _now_iso(),
        "stage": stage,
        "target_agent": target_agent,
        "root_cause_type": root_cause_type,
        "autonomy_tier": "tier-2-core-code" if root_cause_type == "subagent-core-gap" else "tier-1-auto-rework",
        "failed_scope": failed_scope,
        "reason": reason,
        "acceptance_criteria": acceptance_criteria,
        "round": round_num,
        "escalated": escalated,
        "status": "escalated" if escalated else "open",
    }
    state["rework_tickets"].append(ticket)
    if escalated:
        state["status"] = "escalated_to_user"
    elif root_cause_type == "subagent-core-gap":
        state["status"] = "awaiting_tier2_adaptation_approval"
    else:
        state["status"] = "rework_in_progress"
    state["updated_at"] = _now_iso()

    _atomic_write_json(run_dir.expanduser().resolve() / f"{ticket_id}.json", ticket)
    _atomic_write_json(_state_path(run_dir), state)
    return ticket


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("run_dir", type=Path)
    p_init.add_argument("--source", required=True)
    p_init.add_argument("--route", required=True)
    p_init.add_argument("--target-vault", required=True)

    p_st = sub.add_parser("status")
    p_st.add_argument("run_dir", type=Path)

    p_adv = sub.add_parser("advance")
    p_adv.add_argument("run_dir", type=Path)
    p_adv.add_argument("--stage", required=True, choices=STAGES)
    p_adv.add_argument("--artifact")

    p_rej = sub.add_parser("reject")
    p_rej.add_argument("run_dir", type=Path)
    p_rej.add_argument("--stage", required=True, choices=STAGES)
    p_rej.add_argument("--agent", required=True)
    p_rej.add_argument("--reason", required=True)
    p_rej.add_argument("--scope", required=True)
    p_rej.add_argument("--criteria", action="append", required=True)
    p_rej.add_argument("--root-cause-type", default="execution-error")

    p_b = sub.add_parser("beautify")
    p_b.add_argument("run_dir", type=Path)
    p_b.add_argument("--enable", action="store_true", help="User approved enabling optional Agent 5 beautification")
    p_b.add_argument("--skip", action="store_true", help="User declined optional Agent 5 beautification")
    p_b.add_argument("--theme", default="minimal-callout", choices=["minimal-callout", "minimal-clean", "rich-callout"])

    p_g = sub.add_parser("github")
    p_g.add_argument("run_dir", type=Path)
    p_g.add_argument("--enable", action="store_true", help="User approved automatic GitHub push and worklog sync")
    p_g.add_argument("--skip", action="store_true", help="User declined GitHub upload for this run")
    p_g.add_argument("--remote", default="origin")
    p_g.add_argument("--branch", default="main")
    p_g.add_argument("--artifact")

    args = parser.parse_args(argv)
    if args.cmd == "init":
        out = init_run(args.run_dir, source=args.source, route=args.route, target_vault=args.target_vault)
    elif args.cmd == "status":
        out = load_state(args.run_dir)
    elif args.cmd == "advance":
        out = advance_stage(args.run_dir, args.stage, artifact=args.artifact)
    elif args.cmd == "beautify":
        if args.enable == args.skip:
            parser.error("Specify exactly one of --enable or --skip")
        out = configure_optional_beautify(args.run_dir, enabled=args.enable, theme=args.theme)
    elif args.cmd == "github":
        if args.enable == args.skip:
            parser.error("Specify exactly one of --enable or --skip")
        out = configure_github_publish(
            args.run_dir,
            enabled=args.enable,
            remote=args.remote,
            branch=args.branch,
            artifact=args.artifact,
        )
    else:
        out = reject_stage(
            args.run_dir,
            args.stage,
            target_agent=args.agent,
            reason=args.reason,
            failed_scope=args.scope,
            acceptance_criteria=args.criteria,
            root_cause_type=args.root_cause_type,
        )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
