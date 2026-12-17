# Mathmap Canvas 迁移与全库融合流程

> **职责变更说明（v5 架构）**：
> - **单源教材 L1–L4 Canvas 的创建与单源审计**已整体迁至 `book-llmwiki-chunks-agent`（见 `book-llmwiki-chunks-agent/skills/book-canvas-builder/SKILL.md`）。
> - **`mathmap-linker-agent` 不再自行生成单源 L1–L4 Canvas**，仅负责以下两项专职任务（详见 [mathmap-canvas-fusion](../../mathmap-canvas-fusion/SKILL.md)）：
>   1. **迁移单源 Canvas**：运行 `scripts/migrate_source_canvases.py`（历史旧版 `book-graph.json` 兼容 `scripts/import_source_canvases.py`），将单源 `<chunk_out>/canvas/` 无损迁入 `Mathmap/canvas/` 并重写内部链接与课时 YAML `canvas:` 属性；
>   2. **融合全局知识图谱总图 `Mathmap/canvas/miaomathmap.canvas`**：运行 `scripts/fuse_master_canvas.py`，参考已迁入的全部单源 Canvas，将所有 `Mathmap/知识串联/` 下的知识点跨教材融合进 `Mathmap/canvas/miaomathmap.canvas`。

## 标准执行命令

```bash
# 1. 单源 Canvas 迁移（只读预检 → 应用 → 幂等复检）
python3 scripts/migrate_source_canvases.py <vault> --chunk-dir <chunk_out> --source-id <sid> --system "<体系名>"
python3 scripts/migrate_source_canvases.py <vault> --chunk-dir <chunk_out> --source-id <sid> --system "<体系名>" --apply
python3 scripts/migrate_source_canvases.py <vault> --chunk-dir <chunk_out> --source-id <sid> --system "<体系名>"

# 2. 全局总图 miaomathmap.canvas 融合（只读预检 → 应用 → 独立门禁审计 → 幂等复检）
python3 scripts/fuse_master_canvas.py <vault> --dry-run
python3 scripts/fuse_master_canvas.py <vault> --apply
python3 scripts/fuse_master_canvas.py <vault> --audit-only
python3 scripts/fuse_master_canvas.py <vault> --dry-run
```

## 资产边界红线

- 教辅习题树（`exercise-tree`）、同步练习、作业与试卷严禁迁移或生成任何 `.canvas`；
- 迁移与融合均先备份再原子落盘，保护已有手工坐标、尺寸、颜色与手工连线。
