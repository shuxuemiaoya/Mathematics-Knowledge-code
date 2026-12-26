#!/usr/bin/env python3
"""Post-task retrospective and continuous optimization engine for all repo agents and workflows."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from flow_governor import audit_flowcharts, discover_plugins
from impact_analyzer import _git_changed_files, analyze_impact


def _audit_contracts_and_symlinks(repo: Path, installed_plugins_dir: Path | None) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    disk_plugins = {p["dir_name"]: p for p in discover_plugins(repo)}

    # 1. Verify mathmap-pipeline-orchestrator contract dependencies exist on disk
    pipe_contract = repo / "plugins/mathmap/mathmap-pipeline-orchestrator/contracts/pipeline.json"
    if pipe_contract.is_file():
        cfg = json.loads(pipe_contract.read_text(encoding="utf-8"))
        for dep in cfg.get("agent_stage_dependencies", {}):
            if dep not in disk_plugins:
                findings.append(
                    {
                        "tier": "tier-2-proposal",
                        "category": "contract_drift",
                        "target_plugin": "mathmap-pipeline-orchestrator",
                        "detail": f"contracts/pipeline.json 声明的依赖 {dep} 在 plugins/ 下不存在",
                        "recommended_action": "核对插件名或清理失效依赖，并重跑 contract_audit.py",
                    }
                )

    # 2. Verify subjects.json has unique subject codes
    subj_contract = repo / "plugins/mathmap/mathmap-pipeline-orchestrator/contracts/subjects.json"
    if subj_contract.is_file():
        scfg = json.loads(subj_contract.read_text(encoding="utf-8"))
        codes = [v.get("code") for v in scfg.values()]
        if len(codes) != len(set(codes)):
            findings.append(
                {
                    "tier": "tier-2-proposal",
                    "category": "contract_drift",
                    "target_plugin": "mathmap-pipeline-orchestrator",
                    "detail": "contracts/subjects.json 存在重复的学科编码",
                    "recommended_action": "分配唯一 3 位学科码并重跑多学科回归测试",
                }
            )

    # 3. Verify installed plugin symlinks match repo plugins
    if installed_plugins_dir and installed_plugins_dir.is_dir():
        for name, info in sorted(disk_plugins.items()):
            link_path = installed_plugins_dir / name
            expected = (repo / info["rel_dir"]).resolve()
            if not link_path.exists():
                findings.append(
                    {
                        "tier": "tier-1-auto",
                        "category": "installation_drift",
                        "target_plugin": name,
                        "detail": f"仓库插件 {name} 尚未软链安装到 {installed_plugins_dir}",
                        "recommended_action": f"ln -s {expected} {link_path}",
                    }
                )
            elif link_path.resolve() != expected:
                findings.append(
                    {
                        "tier": "tier-1-auto",
                        "category": "installation_drift",
                        "target_plugin": name,
                        "detail": f"已安装插件 {name} 指向 {link_path.resolve()}，与当前仓库路径 {expected} 不一致",
                        "recommended_action": "核对软链目标并保持单一源码源",
                    }
                )

    return findings


def _inspect_run_friction(run_log_dir: Path | None) -> list[dict[str, Any]]:
    if not run_log_dir or not run_log_dir.exists():
        return []
    findings: list[dict[str, Any]] = []
    state_file = run_log_dir / "state.json"
    if state_file.is_file():
        try:
            st = json.loads(state_file.read_text(encoding="utf-8"))
            reworks = st.get("rework_tickets") or []
            if len(reworks) >= 2:
                findings.append(
                    {
                        "tier": "tier-2-proposal",
                        "category": "workflow_friction",
                        "target_plugin": "mathmap-pipeline-orchestrator",
                        "detail": f"本次运行产生 {len(reworks)} 轮返工工单，存在可前置拦截的共性缺口",
                        "recommended_action": "汇总返工根因，补充前置校验或升级对应子 Agent 规则并增加回归测试",
                    }
                )
            if st.get("status") in {"escalated_to_user", "failed"}:
                findings.append(
                    {
                        "tier": "tier-2-proposal",
                        "category": "workflow_failure",
                        "target_plugin": "mathmap-pipeline-orchestrator",
                        "detail": f"运行终态为 {st.get('status')}，建议沉淀为专项边界用例防止复发",
                        "recommended_action": "提取失败样本最小复现用例写入对应插件 tests/",
                    }
                )
        except Exception:
            pass
    return findings


def generate_retrospective(
    repo: Path,
    *,
    task: str,
    changed_files: list[str] | None = None,
    run_log_dir: Path | None = None,
    installed_plugins_dir: Path | None = Path.home() / ".gemini/config/plugins",
) -> dict[str, Any]:
    repo = repo.expanduser().resolve()
    files = changed_files if changed_files is not None else _git_changed_files(repo, mode="working-tree")
    impact = analyze_impact(repo, files)
    flow_audit = audit_flowcharts(repo, check_changed_sync=True)

    actions: list[dict[str, Any]] = []

    # Dimension 1: Flowchart coverage & sync drift
    for issue in flow_audit["blocking_issues"]:
        actions.append(
            {
                "tier": "tier-1-auto",
                "category": "flowchart_sync",
                "target_plugin": issue.get("plugin", "repo-master-orchestrator"),
                "path": issue.get("path"),
                "detail": issue["detail"],
                "recommended_action": "补全/修复对应 Mermaid 流程图并更新 docs/agent-flows/README.md 索引",
            }
        )
    for adv in flow_audit["advisories"]:
        if adv["code"] == "changed_plugin_flowchart_not_updated":
            actions.append(
                {
                    "tier": "tier-1-auto",
                    "category": "flowchart_sync",
                    "target_plugin": adv["plugin"],
                    "path": adv["path"],
                    "detail": adv["detail"],
                    "recommended_action": f"对照源码改动同步更新 {adv['path']} 的 Mermaid 节点/分支",
                }
            )

    # Dimension 2: Cross-plugin ripple-effect sync
    for dst, edges in impact["downstream_impacted_plugins"].items():
        actions.append(
            {
                "tier": "tier-1-auto",
                "category": "global_ripple_sync",
                "target_plugin": dst,
                "detail": f"上游插件发生改动，影响交接契约：{'; '.join(e['contract'] for e in edges)}",
                "recommended_action": f"复核 {dst} 对新契约的兼容性并运行其单元测试",
            }
        )

    # Dimension 3: Missing test coverage on changed plugins
    disk_plugins = {p["dir_name"]: p for p in discover_plugins(repo)}
    for p in impact["directly_changed_plugins"]:
        p_info = disk_plugins.get(p)
        if p_info:
            test_dir = repo / p_info["rel_dir"] / "tests"
            if not (test_dir.is_dir() and any(test_dir.glob("test_*.py"))):
                actions.append(
                    {
                        "tier": "tier-1-auto",
                        "category": "test_coverage",
                        "target_plugin": p,
                        "detail": f"已修改插件 {p} 缺少自动化测试套件（tests/test_*.py）",
                        "recommended_action": f"在 {p_info['rel_dir']}/tests/ 下补充回归测试",
                    }
                )

    # Dimension 4: Contract & symlink health
    actions.extend(_audit_contracts_and_symlinks(repo, installed_plugins_dir))

    # Dimension 5: Run friction / rework analysis
    actions.extend(_inspect_run_friction(run_log_dir))

    tier1 = [a for a in actions if a["tier"] == "tier-1-auto"]
    tier2 = [a for a in actions if a["tier"] == "tier-2-proposal"]

    return {
        "schema_version": "repo-master-retro/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_root": str(repo),
        "task": task,
        "summary": {
            "directly_changed_plugins": impact["directly_changed_plugins"],
            "all_impacted_plugins": impact["all_impacted_plugins"],
            "flowchart_audit_passed": flow_audit["passed"],
            "tier1_auto_actions": len(tier1),
            "tier2_proposal_actions": len(tier2),
            "required_test_commands": impact["required_test_commands"],
        },
        "tier1_auto_actions": tier1,
        "tier2_proposal_actions": tier2,
        "impact_snapshot": {
            "required_flowchart_updates": impact["required_flowchart_updates"],
            "cross_plugin_references_count": len(impact["cross_plugin_references"]),
        },
    }


def render_retro_markdown(retro: dict[str, Any]) -> str:
    s = retro["summary"]
    lines = [
        f"# 任务后自动复盘与全局优化报告",
        "",
        f"- **任务**：{retro['task']}",
        f"- **直接修改插件**：`{', '.join(s['directly_changed_plugins']) or '无'}`",
        f"- **受影响插件**：`{', '.join(s['all_impacted_plugins']) or '无'}`",
        f"- **流程图体检**：`{'PASSED' if s['flowchart_audit_passed'] else 'NEEDS_FIX'}`",
        f"- **优化建议统计**：Tier-1 自动落地 `{s['tier1_auto_actions']}` 项，Tier-2 提案报审 `{s['tier2_proposal_actions']}` 项",
        "",
        "## Tier-1 自动优化项（可直接执行并跑测试验收）",
        "",
    ]
    if retro["tier1_auto_actions"]:
        for i, a in enumerate(retro["tier1_auto_actions"], 1):
            lines.append(f"{i}. **[{a['category']}] `{a['target_plugin']}`**：{a['detail']} → {a['recommended_action']}")
    else:
        lines.append("- 无待修复的 Tier-1 漂移项。")
    lines.extend(["", "## Tier-2 架构/流程优化提案（需用户确认后落地）", ""])
    if retro["tier2_proposal_actions"]:
        for i, a in enumerate(retro["tier2_proposal_actions"], 1):
            lines.append(f"{i}. **[{a['category']}] `{a['target_plugin']}`**：{a['detail']} → {a['recommended_action']}")
    else:
        lines.append("- 本轮未发现需变更核心契约或人工门禁的 Tier-2 提案。")
    if s["required_test_commands"]:
        lines.extend(["", "## 必跑回归验证命令", ""])
        for cmd in s["required_test_commands"]:
            lines.append(f"- `{cmd}`")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("analyze", help="Analyze completed task and emit optimization actions")
    p.add_argument("--repo", type=Path, default=Path("/Users/oven/Documents/Mathematics-Knowledge-code"))
    p.add_argument("--task", required=True)
    p.add_argument("--run-log", type=Path, help="Optional domain orchestrator run directory")
    p.add_argument("--files", nargs="*", help="Optional explicit changed files list")
    p.add_argument("--out", type=Path, help="Write JSON report (and sibling .md)")
    args = parser.parse_args(argv)

    retro = generate_retrospective(
        args.repo,
        task=args.task,
        changed_files=args.files,
        run_log_dir=args.run_log,
    )
    rendered = json.dumps(retro, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
        md_path = args.out.with_suffix(".md")
        md_path.write_text(render_retro_markdown(retro), encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
