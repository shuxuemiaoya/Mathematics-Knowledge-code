#!/usr/bin/env python3
"""Tiered-autonomy sub-agent adaptation proposal workflow for mathmap-pipeline-orchestrator.

- Tier 1 (`tier-1-config`): Per-book profile/adapter tweaks — auto-approved & auto-applied.
- Tier 2 (`tier-2-core-code`): Modifications to any sub-agent's shared core code/rules —
  MUST remain `pending_user_confirmation` with full regression test evidence until explicitly
  approved by the user via `approve`.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pipeline_state import record_proposal_approval, register_adaptation_proposal

VALID_SUBAGENTS = (
    "book-cardification-agent",
    "book-llmwiki-chunks-agent",
    "question-type-graph-agent",
    "question-type-graph",  # legacy alias preserved for backward compatibility
    "mathmap-linker-agent",
    "mathmap-curator-agent",
    "mathmap-beautifier-agent",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _render_proposal_markdown(payload: dict[str, Any]) -> str:
    tier = payload["tier"]
    ver = payload.get("verification", {})
    md = [
        f"# 子 Agent 适配升级提案 · {payload['proposal_id']}",
        "",
        f"- **目标子 Agent**: `{payload['target_agent']}`",
        f"- **自治层级**: `{tier}`（{'自动放行' if tier == 'tier-1-config' else '需用户明确审批后生效'}）",
        f"- **审批状态**: `{payload['approval_status']}`",
        f"- **文档不兼容根因**: {payload['root_cause']}",
        f"- **最小改动方案**: {payload['patch_summary']}",
        f"- **受影响文件**: {', '.join(f'`{f}`' for f in payload.get('affected_files', [])) or '无'}",
        f"- **全量回归测试**: `{ver.get('test_command', '')}` → **{ver.get('test_status', '')}**",
    ]
    if ver.get("executed_by_tool"):
        md.append(f"- **测试执行回执**: exit=`{ver.get('returncode')}`，日志 `{ver.get('log_path')}`")
    if payload.get("approved_by"):
        md.append(f"- **审批记录**: `{payload['approved_by']}` @ `{payload.get('approved_at')}`")
    return "\n".join(md) + "\n"


def create_proposal(
    run_dir: Path,
    *,
    target_agent: str,
    tier: str,
    root_cause: str,
    patch_summary: str,
    affected_files: list[str],
    test_command: str,
    test_status: str | None = None,
    run_tests: bool = False,
    test_cwd: Path | None = None,
) -> dict[str, Any]:
    if target_agent not in VALID_SUBAGENTS:
        raise ValueError(f"Invalid target_agent: {target_agent}")
    if tier not in {"tier-1-config", "tier-2-core-code"}:
        raise ValueError(f"Invalid autonomy tier: {tier}")

    prop_dir = run_dir.expanduser().resolve() / "adaptations"
    prop_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(prop_dir.glob("proposal-*.json"))
    prop_id = f"proposal-{len(existing) + 1:03d}"

    verification: dict[str, Any] = {
        "test_command": test_command,
        "executed_by_tool": False,
    }
    if run_tests:
        cwd = test_cwd.expanduser().resolve() if test_cwd else Path.cwd()
        proc = subprocess.run(
            test_command,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            check=False,
        )
        log_path = prop_dir / f"{prop_id}-test.log"
        log_content = (
            f"$ {test_command}\n"
            f"cwd: {cwd}\n"
            f"returncode: {proc.returncode}\n\n"
            f"=== STDOUT ===\n{proc.stdout}\n"
            f"=== STDERR ===\n{proc.stderr}\n"
        )
        log_path.write_text(log_content, encoding="utf-8")
        resolved_status = "passed" if proc.returncode == 0 else "failed"
        verification.update(
            {
                "test_status": resolved_status,
                "executed_by_tool": True,
                "returncode": proc.returncode,
                "test_cwd": str(cwd),
                "log_path": str(log_path),
            }
        )
    else:
        if test_status not in {"passed", "failed"}:
            raise ValueError("Specify test_status ('passed'/'failed') or pass run_tests=True")
        resolved_status = test_status
        verification["test_status"] = resolved_status

    if tier == "tier-2-core-code" and resolved_status != "passed":
        raise ValueError("Tier 2 core code proposals require passing full unit tests before submission")

    approval_status = "auto_approved_tier1" if tier == "tier-1-config" else "pending_user_confirmation"
    payload: dict[str, Any] = {
        "schema_version": "orchestrator-adaptation-proposal/v1",
        "proposal_id": prop_id,
        "created_at": _now_iso(),
        "target_agent": target_agent,
        "tier": tier,
        "requires_user_confirmation": tier == "tier-2-core-code",
        "approval_status": approval_status,
        "root_cause": root_cause,
        "patch_summary": patch_summary,
        "affected_files": affected_files,
        "verification": verification,
        "approved_at": _now_iso() if tier == "tier-1-config" else None,
        "approved_by": "orchestrator-tier1" if tier == "tier-1-config" else None,
    }
    json_path = prop_dir / f"{prop_id}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (prop_dir / f"{prop_id}.md").write_text(_render_proposal_markdown(payload), encoding="utf-8")

    # Sync proposal into pipeline state.json when present
    register_adaptation_proposal(run_dir, f"adaptations/{prop_id}.json", tier=tier)
    return payload


def approve_proposal(run_dir: Path, proposal_id: str, *, approver: str = "user") -> dict[str, Any]:
    prop_dir = run_dir.expanduser().resolve() / "adaptations"
    path = prop_dir / f"{proposal_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Proposal not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("verification", {}).get("test_status") != "passed":
        raise ValueError("Cannot approve proposal without passing unit tests")
    data["approval_status"] = "approved_by_user"
    data["approved_at"] = _now_iso()
    data["approved_by"] = approver
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (prop_dir / f"{proposal_id}.md").write_text(_render_proposal_markdown(data), encoding="utf-8")

    # Sync approval into pipeline state.json and lift Tier 2 pause when no pending proposals remain
    record_proposal_approval(run_dir, proposal_id, approver=approver)
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_c = sub.add_parser("create")
    p_c.add_argument("run_dir", type=Path)
    p_c.add_argument("--target-agent", required=True, choices=VALID_SUBAGENTS)
    p_c.add_argument("--tier", required=True, choices=["tier-1-config", "tier-2-core-code"])
    p_c.add_argument("--root-cause", required=True)
    p_c.add_argument("--patch-summary", required=True)
    p_c.add_argument("--file", action="append", dest="files", default=[])
    p_c.add_argument("--test-command", required=True)
    p_c.add_argument("--test-status", choices=["passed", "failed"])
    p_c.add_argument("--run-tests", action="store_true", help="Execute --test-command and record real exit code & log")
    p_c.add_argument("--test-cwd", type=Path, help="Working directory when --run-tests is set")

    p_a = sub.add_parser("approve")
    p_a.add_argument("run_dir", type=Path)
    p_a.add_argument("proposal_id")
    p_a.add_argument("--approver", default="user")

    args = parser.parse_args(argv)
    if args.cmd == "create":
        out = create_proposal(
            args.run_dir,
            target_agent=args.target_agent,
            tier=args.tier,
            root_cause=args.root_cause,
            patch_summary=args.patch_summary,
            affected_files=args.files,
            test_command=args.test_command,
            test_status=args.test_status,
            run_tests=args.run_tests,
            test_cwd=args.test_cwd,
        )
    else:
        out = approve_proposal(args.run_dir, args.proposal_id, approver=args.approver)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
