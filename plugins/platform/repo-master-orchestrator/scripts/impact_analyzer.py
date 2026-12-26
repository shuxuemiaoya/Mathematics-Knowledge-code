#!/usr/bin/env python3
"""Global impact & ripple-effect analyzer for local modifications in Mathematics-Knowledge-code."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
TOPOLOGY_PATH = PLUGIN_ROOT / "contracts" / "repo-topology.json"


def load_topology(path: Path = TOPOLOGY_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def discover_disk_plugins(repo: Path) -> dict[str, dict[str, Any]]:
    discovered: dict[str, dict[str, Any]] = {}
    plugins_dir = repo / "plugins"
    if not plugins_dir.is_dir():
        return discovered
    for manifest in sorted(plugins_dir.glob("*/*/plugin.json")):
        rel_dir = manifest.parent.relative_to(repo).as_posix()
        group = manifest.parent.parent.name
        name = manifest.parent.name
        test_dir = manifest.parent / "tests"
        discovered[name] = {
            "name": name,
            "group": group,
            "rel_dir": rel_dir,
            "has_tests": test_dir.is_dir() and any(test_dir.glob("test_*.py")),
            "test_dir": f"{rel_dir}/tests" if test_dir.is_dir() else None,
        }
    return discovered


def _git_changed_files(repo: Path, *, mode: str, base: str | None = None) -> list[str]:
    if mode == "staged":
        cmd = ["git", "-C", str(repo), "diff", "--cached", "--name-only"]
    elif mode == "base" and base:
        cmd = ["git", "-C", str(repo), "diff", "--name-only", base, "HEAD"]
    else:
        # Working tree (tracked modified + staged + untracked under plugins/ and docs/ and scripts/)
        out1 = subprocess.check_output(
            ["git", "-C", str(repo), "status", "--porcelain", "-uall"], text=True
        )
        files: list[str] = []
        for line in out1.splitlines():
            if len(line) >= 4:
                path_part = line[3:].strip()
                if " -> " in path_part:
                    path_part = path_part.split(" -> ", 1)[1]
                files.append(path_part)
        return sorted(set(files))
    out = subprocess.check_output(cmd, text=True)
    return sorted({line.strip() for line in out.splitlines() if line.strip()})


def _extract_exported_symbols(repo: Path, rel_path: str) -> list[str]:
    full = repo / rel_path
    if not full.is_file():
        return []
    text = full.read_text(encoding="utf-8", errors="ignore")
    symbols: list[str] = []
    if rel_path.endswith(".py"):
        for m in re.finditer(r"^(?:def|class)\s+([A-Za-z][A-Za-z0-9_]{3,})\b", text, re.MULTILINE):
            sym = m.group(1)
            if not sym.startswith("_") and sym not in {"main"}:
                symbols.append(sym)
        for m in re.finditer(r'"([a-z0-9-]+/v\d+)"', text):
            symbols.append(m.group(1))
    elif rel_path.endswith(".json"):
        for m in re.finditer(r'"([a-z0-9-]+/v\d+)"', text):
            symbols.append(m.group(1))
    return sorted(set(symbols))[:25]


def _scan_cross_plugin_references(
    repo: Path,
    changed_files: list[str],
    directly_changed_plugins: set[str],
    disk_plugins: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    symbols: list[tuple[str, str]] = []
    for rel in changed_files:
        for sym in _extract_exported_symbols(repo, rel):
            symbols.append((sym, rel))
        if rel.endswith(".py"):
            mod = Path(rel).stem
            if len(mod) >= 5 and mod not in {"__init__"}:
                symbols.append((mod, rel))

    if not symbols:
        return []

    unique_syms: dict[str, str] = {}
    for sym, src in symbols:
        unique_syms.setdefault(sym, src)

    refs: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for plugin_name, meta in disk_plugins.items():
        if plugin_name in directly_changed_plugins:
            continue
        pdir = repo / meta["rel_dir"]
        for candidate in list(pdir.rglob("*.py")) + list(pdir.rglob("*.json")) + list(pdir.rglob("*.md")):
            if "__pycache__" in candidate.parts or "reports" in candidate.parts:
                continue
            try:
                content = candidate.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            rel_cand = candidate.relative_to(repo).as_posix()
            for sym, origin in unique_syms.items():
                if sym in content:
                    key = (plugin_name, rel_cand, sym)
                    if key not in seen:
                        seen.add(key)
                        refs.append(
                            {
                                "target_plugin": plugin_name,
                                "target_file": rel_cand,
                                "symbol": sym,
                                "origin_file": origin,
                            }
                        )
                        if len(refs) >= 60:
                            return refs
    return refs


def analyze_impact(
    repo: Path,
    changed_files: list[str],
    *,
    topology: dict[str, Any] | None = None,
) -> dict[str, Any]:
    repo = repo.expanduser().resolve()
    topo = topology or load_topology()
    disk_plugins = discover_disk_plugins(repo)

    directly_changed: set[str] = set()
    shared_hits: list[dict[str, Any]] = []
    indirect_from_shared: set[str] = set()
    contract_or_handoff_changed = False

    for rel in changed_files:
        norm = rel.replace("\\", "/").lstrip("./")
        parts = norm.split("/")
        if len(parts) >= 3 and parts[0] == "plugins" and parts[2] in disk_plugins:
            if parts[3:4] != ["reports"]:
                directly_changed.add(parts[2])
            if "contracts" in parts or "plugin.json" in parts or "intake_triage.py" in parts or "plan_processing.py" in parts:
                contract_or_handoff_changed = True
            continue
        for prefix, meta in topo.get("shared_modules", {}).items():
            if norm.startswith(prefix.rstrip("/") + "/") or norm == prefix:
                shared_hits.append({"module": prefix, "file": norm, "owner": meta["owner_orchestrator"]})
                indirect_from_shared.update(meta.get("impacted_plugins", []))
                contract_or_handoff_changed = True

    downstream: dict[str, list[dict[str, str]]] = {}
    upstream: dict[str, list[dict[str, str]]] = {}
    for edge in topo.get("handoff_edges", []):
        src, dst, contract_desc = edge["from"], edge["to"], edge["contract"]
        if src in directly_changed and dst not in directly_changed:
            downstream.setdefault(dst, []).append({"via": src, "contract": contract_desc})
        if dst in directly_changed and src not in directly_changed:
            upstream.setdefault(src, []).append({"via": dst, "contract": contract_desc})

    cross_refs = _scan_cross_plugin_references(repo, changed_files, directly_changed, disk_plugins)
    ref_plugins = {r["target_plugin"] for r in cross_refs}

    all_impacted = sorted(
        (directly_changed | indirect_from_shared | set(downstream) | set(upstream) | ref_plugins)
        & set(disk_plugins)
    )

    # Flowcharts required: every directly changed plugin + shared-module owners;
    # README.md if multiple plugins / handoff / contract / meta-orchestrator changed.
    required_flowcharts: list[str] = []
    for p in sorted(directly_changed | {h["owner"] for h in shared_hits if h["owner"] in disk_plugins}):
        required_flowcharts.append(f"docs/agent-flows/{p}.md")
    if contract_or_handoff_changed or len(directly_changed) > 1 or "repo-master-orchestrator" in directly_changed:
        required_flowcharts.append("docs/agent-flows/README.md")
    required_flowcharts = sorted(set(required_flowcharts))

    test_commands: list[str] = []
    for p in all_impacted:
        meta = disk_plugins.get(p)
        if meta and meta.get("has_tests") and meta.get("test_dir"):
            test_commands.append(f"python3 -m unittest discover -s {meta['test_dir']} -v")

    checklist: list[str] = []
    if directly_changed:
        checklist.append(f"核对直接修改插件的文档与规则：{', '.join(sorted(directly_changed))}")
    if downstream:
        checklist.append(
            "检查下游消费插件是否需同步适配新字段/路由/交接契约："
            + ", ".join(sorted(downstream))
        )
    if upstream:
        checklist.append(
            "检查上游生产插件是否需同步更新调用参数或输出格式："
            + ", ".join(sorted(upstream))
        )
    if ref_plugins:
        checklist.append(f"逐一核查跨插件符号引用（{len(cross_refs)} 处命中）：{', '.join(sorted(ref_plugins))}")
    if required_flowcharts:
        checklist.append(f"同步更新并验证 Mermaid 流程图：{', '.join(required_flowcharts)}")
    if test_commands:
        checklist.append(f"运行全部 {len(test_commands)} 个受影响插件单元测试套件并确认全绿")

    return {
        "schema_version": "repo-master-impact/v1",
        "repo_root": str(repo),
        "changed_files_count": len(changed_files),
        "changed_files": changed_files,
        "directly_changed_plugins": sorted(directly_changed),
        "shared_module_hits": shared_hits,
        "downstream_impacted_plugins": downstream,
        "upstream_impacted_plugins": upstream,
        "cross_plugin_references": cross_refs,
        "all_impacted_plugins": all_impacted,
        "required_flowchart_updates": required_flowcharts,
        "required_test_commands": test_commands,
        "global_sync_checklist": checklist,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("/Users/oven/Documents/Mathematics-Knowledge-code"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--working-tree", action="store_true", help="Inspect git working tree changes")
    mode.add_argument("--staged", action="store_true", help="Inspect git staged changes")
    mode.add_argument("--base", help="Compare against a git base revision")
    mode.add_argument("--files", nargs="+", help="Explicit relative file paths")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    repo = args.repo.expanduser().resolve()
    if args.files:
        changed = args.files
    elif args.staged:
        changed = _git_changed_files(repo, mode="staged")
    elif args.base:
        changed = _git_changed_files(repo, mode="base", base=args.base)
    else:
        changed = _git_changed_files(repo, mode="working-tree")

    report = analyze_impact(repo, changed)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
