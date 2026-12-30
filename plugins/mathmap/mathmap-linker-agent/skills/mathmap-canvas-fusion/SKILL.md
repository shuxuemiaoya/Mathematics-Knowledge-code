---
name: mathmap-canvas-fusion
description: 在教材入库后迁移单源画布，生成并核验 BSBSRJA 知识串联总图，兼容旧版 Mathmap。
---

# 教材画布迁移与总图

数学 `KnowledgeGraph` 将总图和一至四层发布到 `canvas/BSBSRJA/`。总图以组织页中的知识串联为节点，每篇只出现一次，箭头表示章内教材顺序。讲解片段留在课时内，总结和例题仅作为分层图中的辅助链接。

1. 保留上游已审核切分包的 `canvas/{一层,二层,三层,四层}/` 路径和文件哈希。Linker 根据导入登记发布分层图，保留原有节点 ID、坐标、颜色和连线。归属不唯一、目标漂移或源清单失配时停止，禁止用 `--force` 跳过核验。
2. 从 `canvas/索引.md` 进入 `BSBSRJA/miaomathmap.canvas` 和各册一层。知识串联的 `canvas` 指向最细详图，Curator 同步 `被画布引用`。不要手工向总图添加知识点卡，旧版融合配置仅供旧版 Mathmap 使用。

详见 [全局融合总图契约](references/miaomathmap-fusion-contract.md)。

## 标准命令流

```bash
# 1. 迁移单源教材 Canvas（默认只读预检，再 --apply 事务落盘，复跑 --dry-run 须 0 变更）
python3 scripts/migrate_source_canvases.py /Users/oven/Documents/miaomathmap \
  --chunk-dir "<chunk_out>" --source-id "<source_id>" --system "<体系名>"
python3 scripts/migrate_source_canvases.py /Users/oven/Documents/miaomathmap \
  --chunk-dir "<chunk_out>" --source-id "<source_id>" --system "<体系名>" --apply

# 2. 生成 BSBSRJA 知识串联总图（先 --dry-run，再 --apply）
python3 scripts/fuse_master_canvas.py /Users/oven/Documents/miaomathmap --dry-run
python3 scripts/fuse_master_canvas.py /Users/oven/Documents/miaomathmap --apply

# 3. 独立融合总图质量门禁审计（100% 覆盖、0 重复、0 断链、0 重叠、0 非法嵌入）
python3 scripts/fuse_master_canvas.py /Users/oven/Documents/miaomathmap --audit-only
```

## 绝对红线

- **绝不在本 Agent 内凭空新建单源 L1–L4 Canvas**（正式教材单源建图全部归 `book-cardification/skills/book-canvas-builder`）；
- **绝不为 `exercise-tree`、刷题教辅、作业或试卷生成或迁移任何 `.canvas`**；
- 每次写入后必须复跑 `--dry-run` 验证严格 0 变更，并运行 `--audit-only` 确认 `gate_passed: true`。
