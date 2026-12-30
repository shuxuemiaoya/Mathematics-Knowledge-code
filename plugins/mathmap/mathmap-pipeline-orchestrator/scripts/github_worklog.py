#!/usr/bin/env python3
"""Record approved work and publish it with 工作记录.md in one GitHub push.

The push command prepares the worklog before committing; it never follows a
business upload with a separate worklog upload. The sync command also supports
reconciling older remote-only logs.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
STATE_MARKER_RE = re.compile(r"<!--\s*mathmap-github-worklog:\s*(\{.*?\})\s*-->", re.DOTALL)
UPSTREAM_PACKAGE_SUBDIRS = ("课本", "教辅", "刷题", "习题", "试卷")
MAX_FULL_DETAIL_ENTRIES = 50
FORBIDDEN_PUSH_PREFIXES = (".mathmap-runs/", "Mathmap/.mathmap-runs/", "KnowledgeGraph/.mathmap-runs/")
CONTENT_ROOT_NAMES = ("KnowledgeGraph", "Mathmap")
FORBIDDEN_PUSH_FILENAMES = {".env", ".env.local", ".DS_Store"}


def _git(repo: Path, *args: str, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.quotePath=false", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=check,
        env=env,
    )


def _resolve_remote_sha(repo: Path, remote: str, branch: str, *, offline: bool = False) -> str | None:
    ref = f"refs/heads/{branch}"
    if not offline:
        proc = _git(repo, "ls-remote", remote, ref, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to query {remote} {ref}: {proc.stderr.strip()}")
        for line in proc.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == ref:
                return parts[0]
        return None
    proc = _git(repo, "rev-parse", "--verify", f"refs/remotes/{remote}/{branch}", check=False)
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def _ensure_commit_present(repo: Path, remote: str, branch: str, sha: str) -> None:
    probe = _git(repo, "cat-file", "-e", f"{sha}^{{commit}}", check=False)
    if probe.returncode != 0:
        fetch = _git(repo, "fetch", remote, branch, check=False)
        if fetch.returncode != 0:
            raise RuntimeError(f"Commit {sha} missing locally and fetch failed: {fetch.stderr.strip()}")


def _is_ancestor(repo: Path, old_sha: str, new_sha: str) -> bool:
    proc = _git(repo, "merge-base", "--is-ancestor", old_sha, new_sha, check=False)
    return proc.returncode == 0


def _read_state(worklog_path: Path, remote: str, branch: str) -> dict[str, Any]:
    default_state: dict[str, Any] = {
        "schema_version": "github-worklog/v1",
        "remote": remote,
        "branch": branch,
        "last_remote_sha": None,
        "entries": [],
    }
    if not worklog_path.is_file():
        return default_state
    raw = worklog_path.read_text(encoding="utf-8", errors="ignore")
    m = STATE_MARKER_RE.search(raw)
    if not m:
        return default_state
    try:
        loaded = json.loads(m.group(1))
        if isinstance(loaded, dict):
            return {
                "schema_version": loaded.get("schema_version", "github-worklog/v1"),
                "remote": str(loaded.get("remote") or remote),
                "branch": str(loaded.get("branch") or branch),
                "last_remote_sha": loaded.get("last_remote_sha"),
                "entries": list(loaded.get("entries") or []),
                "last_content_tree_sha": loaded.get("last_content_tree_sha"),
            }
    except Exception:
        pass
    return default_state


def _snapshot_from_tree(repo: Path, commit_sha: str) -> dict[str, Any]:
    paths = [
        line.strip()
        for line in _git(repo, "ls-tree", "-r", "--name-only", commit_sha).stdout.splitlines()
        if line.strip()
    ]
    counts: dict[str, int] = {
        "total_files": len(paths),
        "knowledge": 0,
        "concept": 0,
        "formula": 0,
        "focus": 0,
        "convention": 0,
        "tip": 0,
        "problem": 0,
        "question": 0,
        "answer": 0,
        "lesson": 0,
        "exercise_page": 0,
        "organization_page": 0,
        "canvas_root": 0,
        "canvas_l1": 0,
        "canvas_l2": 0,
        "canvas_l3": 0,
        "canvas_l4": 0,
        "canvas_l5_plus": 0,
        "attachments": 0,
        "root_docs": 0,
        "chunk_packages": set(),
        "systems": set(),
    }
    for p in paths:
        parts = Path(p).parts
        if len(parts) >= 3 and parts[0] in ("高中", "初中", "小学") and parts[1] in UPSTREAM_PACKAGE_SUBDIRS:
            counts["chunk_packages"].add(f"{parts[1]}/{parts[2]}" if parts[1] != "课本" else parts[2])
        if parts[0] not in CONTENT_ROOT_NAMES:
            continue
        root_name = parts[0]
        sub_p = p[len(root_name) + 1 :]
        sub_p = sub_p.replace("canvas/BSBSRJA/", "canvas/", 1)
        if sub_p in ("mathmap.canvas", "canvas/miaomathmap.canvas"):
            counts["canvas_root"] += 1
        elif len(parts) == 2 and parts[1].endswith(".md"):
            counts["root_docs"] += 1
        elif "/attachments/" in p:
            counts["attachments"] += 1
        elif sub_p.startswith(("讲解性知识点/", "知识点/")) and parts[-1].startswith("知识点-") and p.endswith(".md"):
            counts["knowledge"] += 1
        elif sub_p.startswith("概念或公式/概念/") and p.endswith(".md"):
            counts["concept"] += 1
        elif sub_p.startswith("概念或公式/公式/") and p.endswith(".md"):
            counts["formula"] += 1
        elif sub_p.startswith("概念或公式/重点/") and p.endswith(".md"):
            counts["focus"] += 1
        elif sub_p.startswith("约定与规定/") and p.endswith(".md"):
            counts["convention"] += 1
        elif sub_p.startswith("小提示/") and p.endswith(".md"):
            counts["tip"] += 1
        elif sub_p.startswith("问题袋/") and p.endswith(".md"):
            counts["problem"] += 1
        elif sub_p.startswith("习题/解析/") and parts[-1].startswith("A") and p.endswith(".md"):
            counts["answer"] += 1
        elif sub_p.startswith("习题/") and parts[-1].startswith("Q") and p.endswith(".md"):
            counts["question"] += 1
        elif sub_p.startswith("知识串联/") and p.endswith(".md"):
            counts["lesson"] += 1
            if len(parts) >= 3:
                counts["systems"].add(parts[2])
        elif sub_p.startswith("题型/") and p.endswith(".md"):
            counts["exercise_page"] += 1
        elif sub_p.startswith("组织层/") and p.endswith(".md"):
            counts["organization_page"] += 1
        elif sub_p.startswith("canvas/一层/") and p.endswith(".canvas"):
            counts["canvas_l1"] += 1
        elif sub_p.startswith("canvas/二层/") and p.endswith(".canvas"):
            counts["canvas_l2"] += 1
        elif sub_p.startswith("canvas/三层/") and p.endswith(".canvas"):
            counts["canvas_l3"] += 1
        elif sub_p.startswith("canvas/四层/") and p.endswith(".canvas"):
            counts["canvas_l4"] += 1
        elif sub_p.startswith(("canvas/五层/", "canvas/六层/")) and p.endswith(".canvas"):
            counts["canvas_l5_plus"] += 1

    counts["canvas_total"] = (
        counts["canvas_root"]
        + counts["canvas_l1"]
        + counts["canvas_l2"]
        + counts["canvas_l3"]
        + counts["canvas_l4"]
        + counts["canvas_l5_plus"]
    )
    counts["chunk_packages"] = sorted(counts["chunk_packages"])
    counts["systems"] = sorted(counts["systems"])
    return counts


def _classify_path(rel_path: str) -> str:
    parts = Path(rel_path).parts
    if not parts:
        return "其他"
    if parts[0] in CONTENT_ROOT_NAMES:
        if len(parts) >= 2 and parts[1].startswith("."):
            return f"台账与归档 ({parts[1]})"
        if len(parts) == 2 and parts[1].endswith(".md"):
            return "规范与索引文档"
        if len(parts) >= 2:
            sub = parts[1]
            if sub == "概念或公式" and len(parts) >= 3 and parts[2] in ("概念", "公式", "重点"):
                return f"概念或公式/{parts[2]}"
            return sub
    if parts[0] in ("高中", "初中", "小学"):
        return f"上游切分包 ({parts[0]})"
    if parts[0].startswith(".obsidian"):
        return "Obsidian 配置"
    return "根目录文件"


def _collect_diff_summary(
    repo: Path,
    old_sha: str | None,
    new_sha: str,
    worklog_rel: str,
    *,
    content_tree: bool = False,
    log_tip: str | None = None,
) -> dict[str, Any] | None:
    base = old_sha if (old_sha and (content_tree or _is_ancestor(repo, old_sha, new_sha))) else EMPTY_TREE_SHA
    raw_diff = _git(repo, "diff", "--name-status", "--no-renames", base, new_sha).stdout.splitlines()

    changes: list[tuple[str, str]] = []
    for line in raw_diff:
        if not line.strip():
            continue
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        status_code, path_str = parts[0][0], parts[1].strip()
        if path_str == worklog_rel:
            continue
        changes.append((status_code, path_str))

    if not changes:
        return None

    status_totals = Counter(st for st, _ in changes)
    by_cat: dict[str, Counter[str]] = defaultdict(Counter)
    cat_samples: dict[str, list[str]] = defaultdict(list)
    chapters_touched: set[str] = set()
    books_touched: set[str] = set()
    docs_touched: list[str] = []

    for st, p in changes:
        cat = _classify_path(p)
        by_cat[cat][st] += 1
        parts = Path(p).parts
        if p.startswith(("Mathmap/知识串联/", "KnowledgeGraph/知识串联/")) and len(parts) >= 4:
            books_touched.add(parts[2])
            chapters_touched.add(f"{parts[2]} / {parts[3]}")
        elif len(parts) >= 3 and parts[0] in ("高中", "初中", "小学") and parts[1] in UPSTREAM_PACKAGE_SUBDIRS:
            books_touched.add(f"{parts[1]}/{parts[2]}" if parts[1] != "课本" else parts[2])
        elif cat in ("规范与索引文档", "根目录文件") and len(docs_touched) < 20:
            docs_touched.append(f"{st}:{p}")
        if "/attachments/" not in p and not p.startswith(("Mathmap/.mathmap-linker/", "KnowledgeGraph/.mathmap-linker/", "KnowledgeGraph/.kg-linker/")) and len(cat_samples[cat]) < 6:
            cat_samples[cat].append(f"{st}:{Path(p).name}")

    tip = log_tip if content_tree else new_sha
    rev_range = f"{old_sha}..{tip}" if (old_sha and base != EMPTY_TREE_SHA) else tip
    commits = [
        line.strip()
        for line in _git(
            repo, "log", "--format=%h %ad %s", "--date=format:%Y-%m-%d %H:%M", rev_range
        ).stdout.splitlines()
        if line.strip()
    ] if tip else []

    return {
        "reference_kind": "content-tree" if content_tree else "commit",
        "short_sha": new_sha[:7],
        "full_sha": new_sha,
        "prev_sha": None if base == EMPTY_TREE_SHA else base[:7],
        "pushed_at": datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M"),
        "commits": commits[:20],
        "commits_total": len(commits),
        "total_changed": len(changes),
        "added": status_totals.get("A", 0),
        "modified": status_totals.get("M", 0),
        "deleted": status_totals.get("D", 0),
        "books_touched": sorted(books_touched),
        "chapters_touched": sorted(chapters_touched),
        "docs_touched": docs_touched,
        "by_category": {
            cat: {
                "A": cnt.get("A", 0),
                "M": cnt.get("M", 0),
                "D": cnt.get("D", 0),
                "samples": cat_samples[cat],
            }
            for cat, cnt in sorted(by_cat.items())
        },
    }


def _compact_state_for_storage(state: dict[str, Any]) -> dict[str, Any]:
    """Keep full sample details on latest batches while trimming sample arrays on older history to prevent unbounded comment bloat."""
    compacted_entries: list[dict[str, Any]] = []
    for idx, ent in enumerate(state.get("entries") or []):
        if idx < MAX_FULL_DETAIL_ENTRIES:
            compacted_entries.append(ent)
            continue
        slim = dict(ent)
        slim["commits"] = list(ent.get("commits") or [])[:5]
        slim["by_category"] = {
            cat: {"A": st.get("A", 0), "M": st.get("M", 0), "D": st.get("D", 0)}
            for cat, st in (ent.get("by_category") or {}).items()
        }
        compacted_entries.append(slim)
    result = {
        "schema_version": state.get("schema_version", "github-worklog/v1"),
        "remote": state.get("remote", "origin"),
        "branch": state.get("branch", "main"),
        "last_remote_sha": state.get("last_remote_sha"),
        "entries": compacted_entries,
    }
    if state.get("last_content_tree_sha"):
        result["last_content_tree_sha"] = state["last_content_tree_sha"]
    return result


def _render_worklog(
    remote_url: str,
    branch: str,
    snapshot: dict[str, Any] | None,
    state: dict[str, Any],
) -> str:
    combined = state.get("schema_version") == "github-worklog/v2"
    lines: list[str] = [
        "# Mathmap 工作记录（工作内容与 GitHub 同批上传）" if combined else "# Mathmap 工作记录（GitHub 已上传同步日志）",
        "",
        (
            "> 用户确认上传 GitHub 后，先记录本次工作内容，再将成果与本记录一并提交、上传。上传失败时保留本地批次供重试，是否上传成功以远程核验结果为准。运行缓存与草稿不计入。"
            if combined else
            "> **记录铁律**：本文件**仅记录已成功上传（`git push`）至 GitHub 远程仓库的变更与资产快照**；所有未上传至 GitHub 的本地切分、测试、草稿及运行缓存（如 `.mathmap-runs/`）均**不记入**本文件。"
        ),
        f"> - 目标仓库：`{remote_url}`（分支 `{branch}`）",
        "",
        "---",
        "",
    ]

    entries: list[dict[str, Any]] = list(state.get("entries") or [])
    if snapshot is None or not entries:
        lines.extend(
            [
                "## 当前已上传 GitHub 金库总览快照",
                "",
                "| 指标类别 | 已上传数量 | 说明与核验状态 |",
                "| :--- | :---: | :--- |",
                "| 远程仓库同步状态 | **0 次已推送记录** | 当前远程分支尚未检测到已上传提交；未上传 GitHub 的本地工作暂不记入工作记录 |",
                "",
                "---",
                "",
                "## 已上传 GitHub 更新记录",
                "",
                "> 暂无已上传 GitHub 的同步记录。每次成功执行 `git push` 上传 GitHub 后，请运行（或由总控 Agent 自动执行）",
                "> `python3 scripts/github_worklog.py sync <vault>`，",
                "> 将自动依据远程已接收提交生成并追加本次上传更新明细。",
                "",
            ]
        )
    else:
        snap_sha = str(state.get("last_content_tree_sha") if combined else state.get("last_remote_sha") or "")[:7]
        canvas_detail_parts = []
        if snapshot.get("canvas_root"):
            canvas_detail_parts.append(f"总图 `{snapshot['canvas_root']}`")
        canvas_detail_parts.extend(
            [
                f"L1 `{snapshot['canvas_l1']}`",
                f"L2 `{snapshot['canvas_l2']}`",
                f"L3 `{snapshot['canvas_l3']}`",
                f"L4 `{snapshot['canvas_l4']}`",
            ]
        )
        if snapshot.get("canvas_l5_plus"):
            canvas_detail_parts.append(f"L5+ `{snapshot['canvas_l5_plus']}`")
        lines.extend(
            [
                f"## 本批次成果总览（成果版本树 `{snap_sha}`）" if combined else f"## 当前已上传 GitHub 金库总览快照（基于远程 `{branch}@{snap_sha}`）",
                "",
                "| 指标类别 | 已上传数量 | 说明与核验状态 |",
                "| :--- | :---: | :--- |",
                f"| 已上传教材/体系 | **{len(snapshot['systems'])}** | {', '.join(snapshot['systems']) or '—'} |",
                f"| 上游切分包（`高中/` 等） | **{len(snapshot['chunk_packages'])}** | {', '.join(snapshot['chunk_packages']) or '—'} |",
                f"| 知识点（`知识点/`） | **{snapshot['knowledge']}** | 全局独立原子笔记 |",
                f"| 概念（`概念或公式/概念/`） | **{snapshot['concept']}** | 独立自洽概念卡片 |",
                f"| 公式（`概念或公式/公式/`） | **{snapshot['formula']}** | 独立自洽公式与符号卡片 |",
                f"| 唯一重点（`概念或公式/重点/`） | **{snapshot['focus']}** | 与知识点 1:1 绑定 |",
                f"| 约定与规定 / 小提示 | **{snapshot['convention']} / {snapshot['tip']}** | 默认前提约定与教学边注/提示 |",
                f"| 问题袋（`问题袋/`） | **{snapshot['problem']}** | 保留来源活动前缀 |",
                f"| 习题与解析（`习题/` + `习题/解析/`） | **{snapshot['question']} / {snapshot['answer']}** | `Q...` 与 `A...-01` 绑定编号 |",
                f"| 知识串联 / 题型 / 组织层 | **{snapshot['lesson']} / {snapshot['exercise_page']} / {snapshot['organization_page']}** | 课时串联、练习页与全书目录 |",
                f"| 多层级 Canvas（`canvas/`） | **{snapshot['canvas_total']}** | {' + '.join(canvas_detail_parts)} |",
                f"| 图片附件（`attachments/`） | **{snapshot['attachments']}** | SHA-256 分桶原图 |",
                f"| 成果文件数 | **{snapshot['total_files']}** | 本批次版本树，不含工作记录自身 |" if combined else f"| 已追踪总文件数 | **{snapshot['total_files']}** | 严格统计自已推送至 GitHub 的版本树 |",
                "",
                "---",
                "",
                "## 工作内容与上传批次（最新在前）" if combined else "## 已上传 GitHub 更新记录（按最新推送倒序）",
                "",
            ]
        )

        for idx, ent in enumerate(entries):
            rng = (f"成果树 `{ent['short_sha']}`" if ent.get("reference_kind") == "content-tree" else
                   f"`{ent['prev_sha']}..{ent['short_sha']}`" if ent.get("prev_sha") else f"`{ent['short_sha']}`（首次推送全量基线）")
            lines.extend(
                [
                    f"### [{ent['pushed_at']}] 上传批次 #{len(entries) - idx:03d} · {rng}",
                    "",
                    f"- **变更统计**：共 **{ent['total_changed']}** 个文件（新增 **+{ent['added']}** / 修改 **~{ent['modified']}** / 删除 **-{ent['deleted']}**）",
                ]
            )
            if ent.get("note"):
                lines.append(f"- **同步备注**：{ent['note']}")
            if ent.get("books_touched"):
                lines.append(f"- **涉及教材/切分包**：{', '.join(f'`{b}`' for b in ent['books_touched'])}")
            if ent.get("chapters_touched"):
                lines.append(f"- **涉及章节（{len(ent['chapters_touched'])}）**：{', '.join(ent['chapters_touched'])}")
            if ent.get("docs_touched"):
                lines.append(f"- **根目录/规范变更**：{', '.join(f'`{d}`' for d in ent['docs_touched'])}")
            if ent.get("commits"):
                lines.append("- **包含提交**：")
                for cm in ent["commits"]:
                    lines.append(f"  - `{cm}`")
                total_cm = int(ent.get("commits_total") or len(ent["commits"]))
                omitted = total_cm - len(ent["commits"])
                if omitted > 0:
                    lines.append(f"  - *… 其余 {omitted} 条提交已省略*")
            lines.extend(
                [
                    "",
                    "| 目录类别 | 新增 | 修改 | 删除 | 代表性变更条目 |",
                    "| :--- | :---: | :---: | :---: | :--- |",
                ]
            )
            for cat, stats in ent.get("by_category", {}).items():
                samples = "、".join(f"`{s}`" for s in stats.get("samples", [])[:4]) or "—"
                lines.append(f"| {cat} | {stats.get('A', 0)} | {stats.get('M', 0)} | {stats.get('D', 0)} | {samples} |")
            lines.append("")

    state_json = json.dumps(_compact_state_for_storage(state), ensure_ascii=False, separators=(",", ":"))
    lines.append(f"<!-- mathmap-github-worklog: {state_json} -->")
    lines.append("")
    return "\n".join(lines)


def _content_tree_sha(repo: Path, ref: str, worklog_rel: str) -> str:
    """Hash the published content without the log, avoiding a self-referential SHA."""
    with tempfile.TemporaryDirectory(prefix="mathmap-content-tree-") as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        _git(repo, "read-tree", ref, env=env)
        _git(repo, "update-index", "--force-remove", "--", worklog_rel, env=env)
        return _git(repo, "write-tree", env=env).stdout.strip()


def _recorded_base_sha(repo: Path, state: dict[str, Any], tip: str | None, worklog_rel: str) -> str | None:
    """Find the last recorded content even though its containing commit cannot name itself."""
    if tip and state.get("last_content_tree_sha"):
        for commit in _git(repo, "rev-list", tip).stdout.splitlines():
            if _content_tree_sha(repo, commit, worklog_rel) == state["last_content_tree_sha"]:
                return commit
        return None
    recorded = state.get("last_remote_sha")
    return recorded if tip and recorded and _is_ancestor(repo, recorded, tip) else None


def sync_worklog(
    vault: Path,
    *,
    worklog_rel: str = "Mathmap/工作记录.md",
    remote: str = "origin",
    branch: str = "main",
    note: str = "",
    offline: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    vault = vault.expanduser().resolve()
    worklog_path = vault / worklog_rel
    remote_url_proc = _git(vault, "remote", "get-url", remote, check=False)
    remote_url = remote_url_proc.stdout.strip() if remote_url_proc.returncode == 0 else remote

    remote_sha = _resolve_remote_sha(vault, remote, branch, offline=offline)
    state = _read_state(worklog_path, remote, branch)

    if state.get("last_content_tree_sha"):
        if remote_sha:
            _ensure_commit_present(vault, remote, branch, remote_sha)
            if _content_tree_sha(vault, remote_sha, worklog_rel) == state["last_content_tree_sha"]:
                return {"status": "up_to_date", "remote_sha": remote_sha, "updated": False,
                        "worklog": str(worklog_path), "recorded_entries": len(state["entries"])}
        head = _git(vault, "rev-parse", "--verify", "HEAD", check=False)
        if head.returncode == 0 and _content_tree_sha(vault, head.stdout.strip(), worklog_rel) == state["last_content_tree_sha"]:
            return {"status": "pending_upload", "remote_sha": remote_sha, "updated": False,
                    "worklog": str(worklog_path), "recorded_entries": len(state["entries"])}

    if remote_sha is None:
        new_state = {
            "schema_version": "github-worklog/v1",
            "remote": remote,
            "branch": branch,
            "last_remote_sha": None,
            "entries": [],
        }
        rendered = _render_worklog(remote_url, branch, None, new_state)
        existing = worklog_path.read_text(encoding="utf-8") if worklog_path.is_file() else ""
        changed = rendered != existing
        if changed and not dry_run:
            worklog_path.parent.mkdir(parents=True, exist_ok=True)
            worklog_path.write_text(rendered, encoding="utf-8")
        return {
            "status": "cleared_unpushed",
            "remote_sha": None,
            "updated": changed,
            "worklog": str(worklog_path),
            "recorded_entries": 0,
        }

    _ensure_commit_present(vault, remote, branch, remote_sha)
    if state.get("last_remote_sha") == remote_sha and worklog_path.is_file():
        return {
            "status": "up_to_date",
            "remote_sha": remote_sha,
            "updated": False,
            "worklog": str(worklog_path),
            "recorded_entries": len(state.get("entries", [])),
        }

    base = _recorded_base_sha(vault, state, remote_sha, worklog_rel)
    entry = _collect_diff_summary(vault, base, remote_sha, worklog_rel)
    if entry is None and state.get("entries") and worklog_path.is_file():
        return {
            "status": "up_to_date",
            "remote_sha": state.get("last_remote_sha"),
            "remote_head_sha": remote_sha,
            "updated": False,
            "new_entry_added": False,
            "worklog": str(worklog_path),
            "recorded_entries": len(state.get("entries", [])),
        }
    new_entries = list(state.get("entries") or [])
    if entry is not None:
        if note.strip():
            entry["note"] = note.strip()
        new_entries.insert(0, entry)

    snapshot = _snapshot_from_tree(vault, remote_sha)
    new_state = {
        "schema_version": "github-worklog/v1",
        "remote": remote,
        "branch": branch,
        "last_remote_sha": remote_sha,
        "entries": new_entries,
    }
    rendered = _render_worklog(remote_url, branch, snapshot, new_state)
    existing = worklog_path.read_text(encoding="utf-8") if worklog_path.is_file() else ""
    changed = rendered != existing
    if changed and not dry_run:
        worklog_path.parent.mkdir(parents=True, exist_ok=True)
        worklog_path.write_text(rendered, encoding="utf-8")

    return {
        "status": "synced",
        "remote_sha": remote_sha,
        "updated": changed,
        "new_entry_added": entry is not None,
        "worklog": str(worklog_path),
        "recorded_entries": len(new_entries),
        "snapshot": snapshot,
    }


def _git_push_non_interactive(vault: Path, remote: str, branch: str, *, dry_run: bool = False) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    args = ["git", "-c", "core.quotePath=false", "-C", str(vault), "push"]
    if dry_run:
        args.append("--dry-run")
    args.extend(["-u", remote, branch])
    return subprocess.run(args, capture_output=True, text=True, check=False, env=env)


def _preflight_push_guard(
    vault: Path,
    *,
    paths: list[str] | None = None,
    planned_deletions: list[str] | None = None,
    allow_deletions: bool = False,
    max_file_mb: float = 50.0,
) -> dict[str, Any]:
    """Audit dirty working tree before auto-commit/push for unexpected deletions, forbidden staging/secret files, and oversized files."""
    args = ["status", "--porcelain=v1", "-z", "--untracked-files=all"]
    if paths:
        args.extend(["--", *paths])
    proc = _git(vault, *args)
    records = proc.stdout.split("\0")
    deletions: list[str] = []
    dirty_paths: list[str] = []
    i = 0
    while i < len(records):
        rec = records[i]
        if len(rec) >= 4:
            st, path = rec[:2], rec[3:]
            dirty_paths.append(path)
            if "D" in st:
                deletions.append(path)
            if "R" in st or "C" in st:
                if "R" in st and i + 1 < len(records):
                    deletions.append(records[i + 1])
                i += 1
        i += 1

    accepted = set(planned_deletions or [])
    unexpected_deletions = [] if allow_deletions else sorted(set(deletions) - accepted)

    forbidden_paths: list[str] = []
    oversized_paths: list[dict[str, Any]] = []
    max_bytes = int(max_file_mb * 1024 * 1024)
    for rel in dirty_paths:
        if any(rel.startswith(pref) for pref in FORBIDDEN_PUSH_PREFIXES) or Path(rel).name in FORBIDDEN_PUSH_FILENAMES:
            forbidden_paths.append(rel)
        abs_p = vault / rel
        if abs_p.is_file():
            sz = abs_p.stat().st_size
            if sz > max_bytes:
                oversized_paths.append({"path": rel, "size_mb": round(sz / (1024 * 1024), 2)})

    return {
        "dirty_count": len(dirty_paths),
        "dirty_paths": dirty_paths,
        "deletions": sorted(set(deletions)),
        "unexpected_deletions": unexpected_deletions,
        "forbidden_paths": sorted(set(forbidden_paths)),
        "oversized_paths": oversized_paths,
        "ok": not unexpected_deletions and not forbidden_paths and not oversized_paths,
    }


def push_and_sync(
    vault: Path,
    *,
    worklog_rel: str = "Mathmap/工作记录.md",
    remote: str = "origin",
    branch: str = "main",
    note: str = "",
    auto_commit: bool = True,
    commit_message: str = "",
    push_worklog: bool = True,
    paths: list[str] | None = None,
    planned_deletions: list[str] | None = None,
    allow_deletions: bool = False,
    max_file_mb: float = 50.0,
    dry_run: bool = False,
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """After one upload approval, record work, commit the batch, and push once.

    A private index previews exactly the selected content and preserves unrelated
    staging. Content-tree identities exclude the log, so the same commit can
    carry its own work description without a second bookkeeping commit.
    """
    vault = vault.expanduser().resolve()
    run_receipt = {}
    if run_dir is not None:
        from pipeline_state import load_state
        from runtime_guard import digest, require_state
        state = load_state(run_dir)
        if not state.get("runtime_lock"):
            raise RuntimeError("Publishing with --run-dir requires a locked run")
        require_state(state, vault=vault)
        pub = state["stages"]["stage8_github_publish"]
        if not dry_run and (not pub.get("enabled") or pub.get("branch") != branch or pub.get("remote") != remote):
            raise RuntimeError("This run has no matching user-approved publication decision")
        run_receipt = {"target_identity": state["runtime_lock"]["target"],
                       "run_lock_sha256": digest(state["runtime_lock"])}
    if not push_worklog:
        raise ValueError("Work content and 工作记录.md must be uploaded together")
    rel = Path(worklog_rel)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] == ".git":
        raise ValueError("Worklog must be a vault-relative content path")
    if _git(vault, "symbolic-ref", "--short", "HEAD").stdout.strip() != branch:
        raise RuntimeError("Switch to the requested publish branch before preparing the upload")
    preflight = _preflight_push_guard(vault, paths=paths, planned_deletions=planned_deletions,
                                     allow_deletions=allow_deletions, max_file_mb=max_file_mb)
    if not preflight["ok"]:
        reasons = []
        if preflight["unexpected_deletions"]:
            reasons.append(f"unexpected deletions: {preflight['unexpected_deletions'][:10]}")
        if preflight["forbidden_paths"]:
            reasons.append(f"forbidden staging/secret files: {preflight['forbidden_paths'][:10]}")
        if preflight["oversized_paths"]:
            reasons.append(f"oversized files (>{max_file_mb}MB): {preflight['oversized_paths'][:5]}")
        if not dry_run:
            raise RuntimeError(f"Pre-push safety guard blocked upload ({'; '.join(reasons)})")
    if dry_run:
        return {"status": "dry_run" if preflight["ok"] else "push_failed", "preflight": preflight,
                "would_record_work": True, "would_auto_commit": auto_commit,
                "combined_upload": True, "push_count": 0}

    # Resolve the remote before changing any local file. No upload has occurred.
    remote_sha = _resolve_remote_sha(vault, remote, branch)
    if remote_sha:
        _ensure_commit_present(vault, remote, branch, remote_sha)
    remote_url = _git(vault, "remote", "get-url", remote).stdout.strip()
    head_probe = _git(vault, "rev-parse", "--verify", "HEAD", check=False)
    head = head_probe.stdout.strip() if head_probe.returncode == 0 else None
    worklog_path = vault / worklog_rel
    before = worklog_path.read_bytes() if worklog_path.is_file() else None
    state = _read_state(worklog_path, remote, branch)
    msg = commit_message.strip() or f"chore(vault): record and upload mathmap work ({datetime.now(timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M')})"
    committed_sha = None
    new_entry = False
    with tempfile.TemporaryDirectory(prefix="mathmap-publish-") as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        _git(vault, "read-tree", head or EMPTY_TREE_SHA, env=env)
        if auto_commit:
            _git(vault, "add", "-A", *(["--", *paths] if paths else []), env=env)
        tree = _git(vault, "write-tree", env=env).stdout.strip()
        content_tree = _content_tree_sha(vault, tree, worklog_rel)
        snapshot = _snapshot_from_tree(vault, content_tree)
        if state.get("last_content_tree_sha") == content_tree:
            # Includes a retry of an already committed batch after a failed push.
            rendered = before.decode("utf-8") if before is not None else ""
        else:
            base = _recorded_base_sha(vault, state, head, worklog_rel)
            entry = _collect_diff_summary(vault, base, content_tree, worklog_rel,
                                          content_tree=True, log_tip=head)
            entries = list(state.get("entries") or [])
            if entry:
                if note.strip():
                    entry["note"] = note.strip()
                dirty_content = _git(vault, "diff", "--quiet", head or EMPTY_TREE_SHA, content_tree,
                                     "--", ".", f":(exclude){worklog_rel}", check=False).returncode != 0
                if dirty_content:
                    entry["commits"] = [msg, *entry["commits"]][:20]
                    entry["commits_total"] += 1
                entries.insert(0, entry)
                new_entry = True
            state = {"schema_version": "github-worklog/v2", "remote": remote, "branch": branch,
                     "last_remote_sha": remote_sha, "last_content_tree_sha": content_tree, "entries": entries}
            rendered = _render_worklog(remote_url, branch, snapshot, state)
        prepared = rendered.encode("utf-8")
        if not auto_commit:
            if before != prepared or _git(vault, "diff", "HEAD", "--", worklog_rel).stdout:
                raise RuntimeError("The upload needs a committed work record; enable auto-commit to record and publish together")
        else:
            try:
                if before != prepared:
                    worklog_path.parent.mkdir(parents=True, exist_ok=True)
                    worklog_path.write_bytes(prepared)
                _git(vault, "add", "--", worklog_rel, env=env)
                dirty = _git(vault, "diff", "--cached", "--quiet", head or EMPTY_TREE_SHA,
                             check=False, env=env).returncode != 0
                if dirty:
                    _git(vault, "commit", "-m", msg, env=env)
                    committed_sha = _git(vault, "rev-parse", "HEAD").stdout.strip()
            except BaseException:
                if worklog_path.is_file() and worklog_path.read_bytes() == prepared:
                    if before is None:
                        worklog_path.unlink()
                    else:
                        worklog_path.write_bytes(before)
                raise
            if committed_sha:
                # Refresh only committed paths in the real index; leave other staging intact.
                changed = _git(vault, "diff", "--name-only", "-z", head or EMPTY_TREE_SHA, committed_sha).stdout
                pathspec = Path(tmp) / "committed-paths"
                pathspec.write_bytes(changed.encode("utf-8"))
                if changed:
                    _git(vault, "reset", "--quiet", "HEAD", f"--pathspec-from-file={pathspec}",
                         "--pathspec-file-nul", env=dict(os.environ, GIT_LITERAL_PATHSPECS="1"))
    published_sha = _git(vault, "rev-parse", "HEAD").stdout.strip()
    push_proc = _git_push_non_interactive(vault, remote, branch)
    if push_proc.returncode != 0:
        err = push_proc.stderr.strip() or push_proc.stdout.strip()
        raise RuntimeError(f"GitHub push failed; work content and 工作记录.md remain together in local commit {published_sha} for retry: {err}")
    verified = _resolve_remote_sha(vault, remote, branch)
    if verified != published_sha:
        if not verified:
            raise RuntimeError("Push returned success but the published batch could not be verified remotely")
        _ensure_commit_present(vault, remote, branch, verified)
        if not _is_ancestor(vault, published_sha, verified):
            raise RuntimeError("Remote verification did not include the work-and-record batch")
    res = {"status": "synced", "push_succeeded": True, "combined_upload": True, "push_count": 1,
           "remote_sha": verified, "published_sha": published_sha, "worklog_pushed_sha": published_sha,
           "updated": before != prepared, "new_entry_added": new_entry,
           "worklog": str(worklog_path), "recorded_entries": len(state.get("entries", [])),
           "snapshot": snapshot, "preflight": preflight}
    res.update(run_receipt)
    if committed_sha:
        res["auto_committed_sha"] = committed_sha
    return res


def _resolve_vault_arg(vault_arg: Path | None) -> Path:
    if vault_arg is not None:
        return vault_arg
    env_vault = os.environ.get("MATHMAP_VAULT", "").strip()
    if env_vault:
        return Path(env_vault)
    raise ValueError("Provide vault path argument or set MATHMAP_VAULT environment variable")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    for name in ("sync", "push"):
        p = sub.add_parser(name)
        p.add_argument("vault", type=Path, nargs="?", help="Vault root (defaults to $MATHMAP_VAULT if set)")
        p.add_argument("--worklog", default="Mathmap/工作记录.md")
        p.add_argument("--remote", default="origin")
        p.add_argument("--branch", default="main")
        p.add_argument("--note", default="")
        p.add_argument("--out", type=Path, help="Save the complete publication/verification result outside publishable content")
        if name == "sync":
            p.add_argument("--offline", action="store_true", help="Inspect cached refs/remotes/<remote>/<branch> without ls-remote")
        else:
            p.add_argument("--run-dir", type=Path, help="Validate this run's locked source, target and upload decision")
            p.add_argument("--no-auto-commit", action="store_true", help="Do not auto-stage/commit dirty working tree before pushing")
            p.add_argument("--commit-message", default="", help="Custom commit message when auto-committing")
            p.add_argument("--path", action="append", dest="paths", help="Optional scoped path(s) to stage instead of git add -A")
            p.add_argument("--deletion-manifest", type=Path, help="JSON with planned_deletions array allowed during push")
            p.add_argument("--allow-deletions", action="store_true", help="Explicitly allow deleted files in pre-push guard")
            p.add_argument("--max-file-mb", type=float, default=50.0, help="Reject files larger than this size (MB)")
        p.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    vault_path = _resolve_vault_arg(args.vault)
    if args.cmd == "sync":
        out = sync_worklog(
            vault_path,
            worklog_rel=args.worklog,
            remote=args.remote,
            branch=args.branch,
            note=args.note,
            offline=args.offline,
            dry_run=args.dry_run,
        )
    else:
        planned_del: list[str] = []
        if args.deletion_manifest:
            planned_del = json.loads(args.deletion_manifest.read_text(encoding="utf-8-sig")).get("planned_deletions", [])
        out = push_and_sync(
            vault_path,
            worklog_rel=args.worklog,
            remote=args.remote,
            branch=args.branch,
            note=args.note,
            auto_commit=not args.no_auto_commit,
            commit_message=args.commit_message,
            paths=args.paths,
            planned_deletions=planned_del,
            allow_deletions=args.allow_deletions,
            max_file_mb=args.max_file_mb,
            dry_run=args.dry_run,
            run_dir=args.run_dir,
        )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        brief = {k: out[k] for k in ("status", "push_succeeded", "combined_upload", "published_sha", "worklog", "recorded_entries") if k in out}
        brief["report"] = str(args.out.resolve())
        print(json.dumps(brief, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
