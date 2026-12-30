# 画布迁移与总图

数学 `KnowledgeGraph` 将总图和一至四层发布到 `canvas/BSBSRJA/`。总图以组织页中的知识串联为节点，每篇只出现一次，箭头表示章内教材顺序。讲解片段留在课时内，总结和例题仅作为分层图中的辅助链接。

正式教材切分包由 `book-cardification` 生成，发布与审计见 [mathmap-canvas-fusion](../../mathmap-canvas-fusion/SKILL.md)。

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
