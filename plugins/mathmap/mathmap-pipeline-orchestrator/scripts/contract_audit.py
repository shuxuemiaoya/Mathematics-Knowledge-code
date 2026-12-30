#!/usr/bin/env python3
"""Check/synchronize the small generated Canvas contract, never mathematics."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from pipeline_state import _atomic_write_json
from runtime_guard import CONTRACT_PATH, contract, file_sha
from subject_profiles import content_directory

START = "<!-- mathmap-canvas-contract:start -->"
END = "<!-- mathmap-canvas-contract:end -->"
AGENT_DOCUMENT = Path(__file__).resolve().parents[1] / "AGENTS.md"


def render_contract():
    cfg = contract()
    roles = cfg["canvas"]
    return "\n".join([START, f"职责规范源：总控插件 `contracts/pipeline.json`（revision {cfg['revision']}）。",
                       f"- 单源正式教材 L1–L4 创建：`{roles['source_creator']}`。",
                       f"- 单源 Canvas 无损迁移：`{roles['source_migrator']}`。",
                       f"- 全库总图融合：`{roles['master_fuser']}`。",
                       "- Curator 只做内容/链接/属性治理及反链，不创建 Canvas。",
                       "- 教辅题型树、试卷和 Beautifier 严格零 Canvas。", END])


def _managed(text):
    block = render_contract()
    if START in text or END in text:
        if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
            raise ValueError("Malformed managed contract block")
        return text[:text.index(START)] + block + text[text.index(END) + len(END):]
    return text.rstrip() + "\n\n" + block + "\n"


def plan_sync(vault, *, agent_document=AGENT_DOCUMENT):
    """Only four explicitly named policy documents are writable by this sync."""
    vault = Path(vault).resolve()
    content = content_directory(vault)
    docs = vault / content / "docs"
    paths = [Path(agent_document), vault / "AGENTS.md", vault / content / "AGENTS.md",
             (docs if docs.is_dir() else vault / content) / "来源导入与迁移规范.md"]
    changes = []
    for p in paths:
        if not p.is_file():
            continue
        old = p.read_text(encoding="utf-8")
        new = old
        if p == Path(agent_document):
            new = _managed(new)
        elif p == vault / "AGENTS.md":
            lines = new.splitlines(keepends=True)
            lines = [line for line in lines if not (line.startswith("- **唯一生成引擎**")
                     and "mathmap-curator-agent" in line and "严禁产出" in line)]
            new = _managed("".join(lines))
        elif p.name == "AGENTS.md":
            new = new.replace("Curator 独占 L1–L4+ 全层级画布构建、手工布局保护与质检",
                              "Book 单源建图、Linker 迁移与全库融合、手工布局保护与质检")
        else:
            new = new.replace(
                "`mathmap-curator-agent` 对新增章节增量生成 L4/L3/L2 画布并更新 L1 全书图、`canvas/索引.md` 与受影响文件的双向反向引用，手工调整过的旧章节画布布局 100% 保留。",
                "`book-cardification` 在上游创建新增章节的单源 L1–L4 画布，`mathmap-linker-agent` 无损迁移、更新 `canvas/索引.md` 并增量融合总图；`mathmap-curator-agent` 同步受影响笔记的反向引用。手工布局与连线保持不变。")
        if new != old:
            changes.append({"path": str(p.resolve()), "before_sha256": file_sha(p), "text": new})
    return changes


def audit_documents(vault, *, agent_document=AGENT_DOCUMENT):
    changes = plan_sync(vault, agent_document=agent_document)
    return {"passed": not changes, "contract_revision": contract()["revision"],
            "issues": [{"code": "canvas_contract_drift", "path": c["path"]} for c in changes]}


def sync_documents(vault, backup_dir, *, agent_document=AGENT_DOCUMENT):
    changes = plan_sync(vault, agent_document=agent_document)
    backup_dir = Path(backup_dir)
    if backup_dir.exists():
        raise ValueError("Use a new backup directory")
    for row in changes:
        if file_sha(row["path"]) != row["before_sha256"]:
            raise ValueError("Policy document changed after planning")
    backup_dir.mkdir(parents=True)
    _atomic_write_json(backup_dir / "plan.json", changes)
    originals = {c["path"]: Path(c["path"]).read_bytes() for c in changes}
    for n, (path, raw) in enumerate(originals.items()):
        (backup_dir / f"{n:02d}.md").write_bytes(raw)
    try:
        for row in changes:
            Path(row["path"]).write_text(row["text"], encoding="utf-8")
    except BaseException:
        for path, raw in originals.items():
            Path(path).write_bytes(raw)
        raise
    return {"passed": True, "updated": len(changes), "backup": str(backup_dir.resolve()),
            "paths": [c["path"] for c in changes]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args(argv)
    if args.apply and not args.backup:
        parser.error("--apply requires a fresh --backup directory")
    result = sync_documents(args.vault, args.backup) if args.apply else audit_documents(args.vault)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
