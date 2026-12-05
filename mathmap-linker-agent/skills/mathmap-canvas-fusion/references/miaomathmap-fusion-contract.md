# `Mathmap/canvas/miaomathmap.canvas` 全局融合总图契约（v1）

## 1. 定位与命名

- **唯一路径**：`Mathmap/canvas/miaomathmap.canvas`（白名单豁免 `canvas-` 前缀）。
- **唯一归属**：`mathmap-linker-agent`（`scripts/fuse_master_canvas.py`），在每次正式教材入库并完成单源 Canvas 迁移后增量运行。
- **核心目标**：打破单书边界，提供覆盖全库所有 `Mathmap/知识串联/` 知识点的宏观数学知识网络；单书按教学时序展开的细节仍留在各单源 `canvas/{一层,二层,三层,四层}/` 中。

## 2. 节点与卡片契约

1. **100% 知识点覆盖**：凡出现在任意教材 `Mathmap/知识串联/**/*.md` 中的 `知识点/*.md`（以及默认纳入的单源画布前置基础知识点），均须在 `miaomathmap.canvas` 中出现**恰好一次**（`missing_knowledge_points == 0`、`duplicate_knowledge_points == 0`）。
2. **纯轻量链接卡**：每张知识点卡片正文仅包含 `[[Mathmap/知识点/知识点-xxx|精炼短名]]`（短名优先取自单源二层画布精炼短名，否则取知识点标题），**严禁使用 `![[...]]` 嵌入重点或正文**，确保 350–1000+ 节点在 Obsidian Canvas 中流畅渲染。
3. **跨源学科主题域**：按数学内容本质（而非书册编号）划分为跨教材主题域（配置保存在 `Mathmap/.mathmap-linker/miaomathmap-fusion-spec.json`），每个主题域顶部放置域标题卡（附对应单源二层章图快捷链接），域内按子主题纵列排布。新增教材中未命中既有域规则的知识点自动归入后备章节域，永不遗漏。
4. **严格零重叠与手工布局保护**：所有非分组节点两两包围盒零重叠；增量更新时 100% 保留已有节点的 `id/x/y/width/height/color/text` 与手工连线，新增知识点通过包围盒避让落位。

## 3. 连线来源与视觉区分

- **域内拓扑边（默认深色）**：自动参考全库已迁入的 `Mathmap/canvas/{二层,三层,四层}/` 提取经核验的直接知识点连边及边标签（优先保留 L3/L4 带标签推导边，去自环与反向重复）。
- **跨章 / 跨册核心依赖边（绿色 `color: "4"`，带中文关系标签）**：由 LLM 审定并记录在 `miaomathmap-fusion-spec.json` 的 `cross_domain_edges` 中，清晰呈现集合→函数、不等式→最值、三角函数→向量/复数/解三角形、集合运算→随机事件概率等跨册知识脉络。

## 4. 验收门禁（`fuse_master_canvas.py --audit-only`）

- JSON 合法，节点 ID 与边 ID 全唯一，零悬空边端点；
- `coverage_ratio == 1.0`（0 漏知识点，0 重复知识点）；
- `broken_links == 0`、`node_overlaps == 0`、`forbidden_embeds_on_master_canvas == 0`；
- 再次运行 `fuse_master_canvas.py --dry-run` 返回 `status: "no_changes"`（跨进程幂等）。
