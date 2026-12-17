---
name: mathmap-canvas-fusion
description: >-
  MathMap Linker 专属 Canvas 迁移与全库融合技能：仅负责 (1) 将 book-llmwiki-chunks-agent 产出的单源 L1-L4 Canvas
  迁移至 Mathmap/canvas/ 并无损重写路径链接；(2) 参考所有单源 Canvas，将 Mathmap/知识串联/ 中的全部知识点跨源融合进
  Mathmap/canvas/miaomathmap.canvas（支持手工布局保护与门禁审计）。严禁自行新建单源 L1-L4 Canvas，严禁为教辅习题树生成 Canvas。
---

# MathMap Canvas 迁移与全库融合（mathmap-canvas-fusion）

本技能严格限定 `mathmap-linker-agent` 对 Canvas 的全部权限——**只做两件事**：

1. **单源 Canvas 迁移（`scripts/migrate_source_canvases.py`）**
   - 将上游 `book-llmwiki-chunks-agent` 在单书切分包 `<chunk_out>/canvas/{一层,二层,三层,四层}/` 生成的单源画布，事务性迁移至 `<vault>/Mathmap/canvas/` 对应层级目录；
   - **100% 保留**节点 ID、坐标、尺寸、颜色、分组、手工批注与连线，仅按入库映射表重写内部链接指向 `Mathmap/` 正式原子/课时路径；
   - 同步 `Mathmap/canvas/索引.md`、`知识串联/` 课时 YAML `canvas:` 属性与 `.mathmap-linker/source-canvas-registry.json`；
   - 若目标画布已有未登记的手工改动，默认阻断防覆盖（绝不静默覆盖）。

2. **全局知识图谱融合总图（`scripts/fuse_master_canvas.py` → `Mathmap/canvas/miaomathmap.canvas`）**
   - 遍历全库所有教材体系的 `Mathmap/知识串联/`，采集 **100% 知识点**（含可选的单源画布前置基础知识点如 `知识点-量词的概念与作用.md`）；
   - 参考 `Mathmap/canvas/{一层,二层,三层,四层}/` 中的全部单源画布，自动挖掘经核验的知识点间推导边、边标签与二层精炼短名；
   - 结合 LLM 审定的跨教材主题域与跨章/跨册依赖配置（`Mathmap/.mathmap-linker/miaomathmap-fusion-spec.json`），将全库知识点打破单书边界融合进 `Mathmap/canvas/miaomathmap.canvas`；
   - 采用轻量纯链接卡片（`[[Mathmap/知识点/知识点-xxx|短名]]`，零 `![[...]]` 嵌入、零节点重叠），增量更新时 100% 保留已有节点坐标与手工连线。

详见 [全局融合总图契约](references/miaomathmap-fusion-contract.md)。

## 标准命令流

```bash
# 1. 迁移单源教材 Canvas（先 --dry-run 预检，再 --apply 事务落盘，复跑 --dry-run 须 0 变更）
python3 scripts/migrate_source_canvases.py /Users/oven/Documents/miaomathmap \
  --chunk-dir "<chunk_out>" --source-id "<source_id>" --system "<体系名>"
python3 scripts/migrate_source_canvases.py /Users/oven/Documents/miaomathmap \
  --chunk-dir "<chunk_out>" --source-id "<source_id>" --system "<体系名>" --apply

# 2. 融合全部知识串联知识点至 Mathmap/canvas/miaomathmap.canvas（先 --dry-run，再 --apply）
python3 scripts/fuse_master_canvas.py /Users/oven/Documents/miaomathmap --dry-run
python3 scripts/fuse_master_canvas.py /Users/oven/Documents/miaomathmap --apply

# 3. 独立融合总图质量门禁审计（100% 覆盖、0 重复、0 断链、0 重叠、0 非法嵌入）
python3 scripts/fuse_master_canvas.py /Users/oven/Documents/miaomathmap --audit-only
```

## 绝对红线

- **绝不在本 Agent 内凭空新建单源 L1–L4 Canvas**（单源建图全部归 `book-llmwiki-chunks-agent/skills/book-canvas-builder`）；
- **绝不为 `exercise-tree`、刷题教辅、作业或试卷生成或迁移任何 `.canvas`**；
- 每次写入后必须复跑 `--dry-run` 验证严格 0 变更，并运行 `--audit-only` 确认 `gate_passed: true`。
