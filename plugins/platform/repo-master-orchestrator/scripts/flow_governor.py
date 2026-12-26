#!/usr/bin/env python3
"""Whole-repository Mermaid flowchart governor: audit, syntax check, and scaffold generator."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any

MERMAID_BLOCK_RE = re.compile(r"^```mermaid[ \t]*\r?\n(.*?)^```[ \t]*\r?$", re.MULTILINE | re.DOTALL)
VALID_HEADERS = (
    "flowchart ",
    "graph ",
    "sequenceDiagram",
    "stateDiagram",
    "classDiagram",
    "erDiagram",
    "xychart-beta",
)


def extract_mermaid_blocks(markdown: str) -> list[str]:
    blocks: list[str] = []
    for raw in MERMAID_BLOCK_RE.findall(markdown):
        lines = [line.strip() for line in raw.splitlines() if line.strip() and not line.lstrip().startswith("%%")]
        if lines:
            blocks.append("\n".join(lines))
    return blocks


def validate_mermaid_syntax(block: str) -> list[str]:
    errors: list[str] = []
    lines = block.splitlines()
    if len(lines) < 2:
        errors.append("Mermaid 图块少于 2 行有效内容")
        return errors
    if not any(lines[0].startswith(h) for h in VALID_HEADERS):
        errors.append(f"不支持或缺失的 Mermaid 图表头: {lines[0]!r}")
    if block.count('"') % 2 != 0:
        errors.append("Mermaid 节点标签双引号未成对闭合")
    return errors


def discover_plugins(repo: Path) -> list[dict[str, Any]]:
    plugins: list[dict[str, Any]] = []
    for manifest in sorted((repo / "plugins").glob("*/*/plugin.json")):
        try:
            meta = json.loads(manifest.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        plugins.append(
            {
                "dir_name": manifest.parent.name,
                "group": manifest.parent.parent.name,
                "rel_dir": manifest.parent.relative_to(repo).as_posix(),
                "display_name": meta.get("displayName") or meta.get("name") or manifest.parent.name,
                "description": meta.get("description", ""),
            }
        )
    return plugins


def _git_head_text(repo: Path, rel_path: str) -> str:
    res = subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{rel_path}"], capture_output=True, text=True)
    return res.stdout if res.returncode == 0 else ""


def _git_changed_plugins(repo: Path) -> set[str]:
    res = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "-uall"], capture_output=True, text=True)
    if res.returncode != 0:
        return set()
    changed: set[str] = set()
    for line in res.stdout.splitlines():
        if len(line) < 4:
            continue
        p = line[3:].strip()
        if " -> " in p:
            p = p.split(" -> ", 1)[1]
        parts = p.split("/")
        if len(parts) >= 4 and parts[0] == "plugins" and parts[3] != "reports":
            changed.add(parts[2])
    return changed


def audit_flowcharts(repo: Path, *, check_changed_sync: bool = True) -> dict[str, Any]:
    repo = repo.expanduser().resolve()
    flows_dir = repo / "docs" / "agent-flows"
    index_path = flows_dir / "README.md"
    plugins = discover_plugins(repo)
    plugin_names = {p["dir_name"] for p in plugins}

    blocking_issues: list[dict[str, Any]] = []
    advisories: list[dict[str, Any]] = []

    if not index_path.is_file():
        blocking_issues.append({"code": "missing_index", "path": "docs/agent-flows/README.md", "detail": "缺少仓库流程图总览入口"})
        index_text = ""
    else:
        index_text = index_path.read_text(encoding="utf-8")
        index_blocks = extract_mermaid_blocks(index_text)
        if not index_blocks:
            blocking_issues.append({"code": "empty_index_diagram", "path": "docs/agent-flows/README.md", "detail": "总览入口缺少 Mermaid 总图"})
        for idx, blk in enumerate(index_blocks, 1):
            for err in validate_mermaid_syntax(blk):
                blocking_issues.append({"code": "mermaid_syntax_error", "path": "docs/agent-flows/README.md", "block": idx, "detail": err})

    changed_plugins = _git_changed_plugins(repo) if check_changed_sync else set()

    plugin_reports: list[dict[str, Any]] = []
    for p in plugins:
        name = p["dir_name"]
        rel_flow = f"docs/agent-flows/{name}.md"
        flow_path = repo / rel_flow
        exists = flow_path.is_file()
        in_index = f"]({name}.md)" in index_text
        blocks = extract_mermaid_blocks(flow_path.read_text(encoding="utf-8")) if exists else []
        syntax_errors: list[str] = []
        for blk in blocks:
            syntax_errors.extend(validate_mermaid_syntax(blk))

        mermaid_changed_vs_head = False
        if exists:
            head_blocks = extract_mermaid_blocks(_git_head_text(repo, rel_flow))
            mermaid_changed_vs_head = blocks != head_blocks

        if not exists or not blocks:
            blocking_issues.append(
                {
                    "code": "missing_plugin_flowchart",
                    "plugin": name,
                    "path": rel_flow,
                    "detail": f"插件 {name} 缺少包含 Mermaid 图块的分图 {rel_flow}",
                }
            )
        if not in_index:
            blocking_issues.append(
                {
                    "code": "missing_index_entry",
                    "plugin": name,
                    "path": "docs/agent-flows/README.md",
                    "detail": f"总览入口未链接分图 ({name}.md)",
                }
            )
        for err in syntax_errors:
            blocking_issues.append({"code": "mermaid_syntax_error", "plugin": name, "path": rel_flow, "detail": err})
        if check_changed_sync and name in changed_plugins and exists and not mermaid_changed_vs_head:
            advisories.append(
                {
                    "code": "changed_plugin_flowchart_not_updated",
                    "plugin": name,
                    "path": rel_flow,
                    "detail": f"工作区中 {name} 存在改动，但 {rel_flow} 的 Mermaid 图块尚未产生相对 HEAD 的可见更新",
                }
            )

        plugin_reports.append(
            {
                "plugin": name,
                "group": p["group"],
                "flowchart": rel_flow,
                "exists": exists,
                "in_index": in_index,
                "mermaid_blocks": len(blocks),
                "changed_in_working_tree": name in changed_plugins,
                "mermaid_changed_vs_head": mermaid_changed_vs_head,
            }
        )

    # Check orphaned flowcharts
    orphan_flowcharts: list[str] = []
    if flows_dir.is_dir():
        for md in sorted(flows_dir.glob("*.md")):
            if md.name == "README.md":
                continue
            if md.stem not in plugin_names:
                orphan_flowcharts.append(md.relative_to(repo).as_posix())
                advisories.append(
                    {
                        "code": "orphan_flowchart",
                        "path": md.relative_to(repo).as_posix(),
                        "detail": f"存在未对应任何插件的分图 {md.name}",
                    }
                )

    return {
        "schema_version": "repo-master-flow-audit/v1",
        "repo_root": str(repo),
        "passed": len(blocking_issues) == 0,
        "plugin_count": len(plugins),
        "blocking_issues": blocking_issues,
        "advisories": advisories,
        "orphan_flowcharts": orphan_flowcharts,
        "plugins": plugin_reports,
    }


def scaffold_flowchart(repo: Path, plugin_name: str, *, overwrite: bool = False) -> Path:
    repo = repo.expanduser().resolve()
    matches = [p for p in discover_plugins(repo) if p["dir_name"] == plugin_name]
    if not matches:
        raise FileNotFoundError(f"Plugin not found under plugins/*/: {plugin_name}")
    info = matches[0]
    plugin_dir = repo / info["rel_dir"]
    scripts = sorted(p.name for p in (plugin_dir / "scripts").glob("*.py")) if (plugin_dir / "scripts").is_dir() else []
    skills = sorted(p.parent.name for p in (plugin_dir / "skills").glob("*/SKILL.md")) if (plugin_dir / "skills").is_dir() else []

    out_path = repo / "docs" / "agent-flows" / f"{plugin_name}.md"
    if out_path.exists() and not overwrite:
        raise FileExistsError(f"Flowchart already exists (pass --overwrite to replace): {out_path}")

    script_hint = " / ".join(scripts[:4]) if scripts else "入口脚本待补充"
    skill_hint = "、".join(skills) if skills else "技能入口待补充"
    content = f"""# {info['display_name']} · 流程结构图

[返回总图](README.md) · `{plugin_name}`

```mermaid
flowchart TB
    A["输入任务或源文件"] --> B["前置校验与范围锁定（{skill_hint}）"]
    B --> C{{"校验是否通过？"}}
    C -->|否| F["阻断并输出缺陷/缺失清单"]
    C -->|是| D["核心执行（{script_hint}）"]
    D --> E{{"质量门禁与回归自检？"}}
    E -->|不合格| R["定向返工或回滚"]
    R --> D
    E -->|通过| G["交付结构化报告与产物"]
```

| 维度 | 说明 |
| --- | --- |
| 插件位置 | `{info['rel_dir']}` |
| 技能入口 | {skill_hint} |
| 核心脚本 | {script_hint} |
| 职责概要 | {info['description'] or '请对照源码补全详细判断条件与交接产物。'} |
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    p_audit = sub.add_parser("audit", help="Audit all plugin flowcharts and index links")
    p_audit.add_argument("--repo", type=Path, default=Path("/Users/oven/Documents/Mathematics-Knowledge-code"))
    p_audit.add_argument("--no-change-sync", action="store_true")
    p_audit.add_argument("--out", type=Path)

    p_scaf = sub.add_parser("scaffold", help="Generate starter flowchart for a plugin")
    p_scaf.add_argument("--repo", type=Path, default=Path("/Users/oven/Documents/Mathematics-Knowledge-code"))
    p_scaf.add_argument("--plugin", required=True)
    p_scaf.add_argument("--overwrite", action="store_true")

    args = parser.parse_args(argv)
    if args.action == "audit":
        report = audit_flowcharts(args.repo, check_changed_sync=not args.no_change_sync)
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(rendered, encoding="utf-8")
        print(rendered, end="")
        return 0 if report["passed"] else 1
    out_path = scaffold_flowchart(args.repo, args.plugin, overwrite=args.overwrite)
    print(json.dumps({"scaffolded": str(out_path)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
