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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VALID_SUBAGENTS = (
    "book-llmwiki-chunks-agent",
    "question-type-graph",
    "mathmap-linker-agent",
    "mathmap-curator-agent",
    "mathmap-beautifier-agent",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_proposal(
    run_dir: Path,
    *,
    target_agent: str,
    tier: str,
    root_cause: str,
    patch_summary: str,
    affected_files: list[str],
    test_command: str,
    test_status: str,
) -> dict[str, Any]:
    if target_agent not in VALID_SUBAGENTS:
        raise ValueError(f"Invalid target_agent: {target_agent}")
    if tier not in {"tier-1-config", "tier-2-core-code"}:
        raise ValueError(f"Invalid autonomy tier: {tier}")
    if tier == "tier-2-core-code" and test_status != "passed":
        raise ValueError("Tier 2 core code proposals require passing full unit tests before submission")

    prop_dir = run_dir.expanduser().resolve() / "adaptations"
    prop_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(prop_dir.glob("proposal-*.json"))
    prop_id = f"proposal-{len(existing) + 1:03d}"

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
        "verification": {
            "test_command": test_command,
            "test_status": test_status,
        },
        "approved_at": _now_iso() if tier == "tier-1-config" else None,
        "approved_by": "orchestrator-tier1" if tier == "tier-1-config" else None,
    }
    json_path = prop_dir / f"{prop_id}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        f"# 子 Agent 适配升级提案 · {prop_id}",
        "",
        f"- **目标子 Agent**: `{target_agent}`",
        f"- **自治层级**: `{tier}`（{'自动放行' if tier == 'tier-1-config' else '需用户明确审批后生效'}）",
        f"- **审批状态**: `{approval_status}`",
        f"- **文档不兼容根因**: {root_cause}",
        f"- **最小改动方案**: {patch_summary}",
        f"- **受影响文件**: {', '.join(f'`{f}`' for f in affected_files) or '无'}",
        f"- **全量回归测试**: `{test_command}` → **{test_status}**",
    ]
    (prop_dir / f"{prop_id}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return payload


def approve_proposal(run_dir: Path, proposal_id: str, *, approver: str = "user") -> dict[str, Any]:
    path = run_dir.expanduser().resolve() / "adaptations" / f"{proposal_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Proposal not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("verification", {}).get("test_status") != "passed":
        raise ValueError("Cannot approve proposal without passing unit tests")
    data["approval_status"] = "approved_by_user"
    data["approved_at"] = _now_iso()
    data["approved_by"] = approver
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
    p_c.add_argument("--test-status", required=True, choices=["passed", "failed"])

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
        )
    else:
        out = approve_proposal(args.run_dir, args.proposal_id, approver=args.approver)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
