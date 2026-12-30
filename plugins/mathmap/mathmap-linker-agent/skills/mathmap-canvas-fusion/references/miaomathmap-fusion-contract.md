# 数学 KnowledgeGraph 画布契约

数学 `KnowledgeGraph` 将总图和一至四层发布到 `canvas/BSBSRJA/`。总图以组织页中的知识串联为节点，每篇只出现一次，箭头表示章内教材顺序。讲解片段留在课时内，总结和例题仅作为分层图中的辅助链接。

- `canvas/BSBSRJA/miaomathmap.canvas` 使用 `mathmap_lesson_id` 和 `mathmap_file` 对应课时。按册、章与单元组织，单课章节允许没有箭头。阅读、探究、小结等独立学习单元可以直接进入组织页中的串联文件。独立总结卡不得作为学习单元。
- 增量发布保留已登记的分层图和已有总图布局。既有入口与目录不符时先复核，禁止自动覆盖手工图。审计检查一课一块、章内顺序、详图链接、节点重叠和悬空边。写入后复跑应为 `no_changes`。
- 物理库沿用学科配置。下述旧规则只适用于旧版 `Mathmap/`。

# 旧版 `Mathmap/canvas/miaomathmap.canvas` 全局融合总图契约（v1）

## 1. 定位与命名

- **唯一路径**：`Mathmap/canvas/miaomathmap.canvas`（白名单豁免 `canvas-` 前缀）。
- **唯一归属**：`mathmap-linker-agent`（`scripts/fuse_master_canvas.py`），在每次正式教材入库并完成单源 Canvas 迁移后增量运行。
- **核心目标**：打破单书边界，提供覆盖全库所有 `Mathmap/知识串联/` 知识点的宏观数学知识网络；单书按教学时序展开的细节仍留在各单源 `canvas/{一层,二层,三层,四层}/` 中。

## 2. 风格、来源与强逻辑契约（对标 `ovenmathmap/Mathmap/mathmap.canvas`）

1. **严格 100% 源自 `知识串联/`**：`miaomathmap.canvas` 上的每一个知识点都必须直接来自 `Mathmap/知识串联/**/*.md`（`missing_knowledge_points == 0`、`non_lesson_kp_forbidden == 0`、`duplicate_knowledge_points == 0`），严禁混入未进入 `知识串联/` 的孤立知识点。
2. **按所属数学学科三层嵌套分组**：使用无底色透明 Obsidian Canvas `group` 框按「一级学科（数理逻辑与预备基础 / 代数与函数分析 / 几何与向量 / 概率与数理统计）→ 专题模块 → 子主题」嵌套组织，子主题内按拓扑推导深度自左向右（`right → left` 为主、`bottom → top` 为辅）排布。
3. **语义配色与轻量纯链接卡**：核心正课知识点采用橙色（`color: "2"`）、阅读/探究/建模/史料拓展采用青色（`color: "5"`）、章末思想总结采用绿色（`color: "4"`）；正文仅保留 `[[Mathmap/知识点/知识点-xxx|精炼短名]]`，**严禁 `![[...]]` 嵌入**。
4. **强逻辑推导网络与零孤立节点**：融合单源 Canvas 挖掘边、审定域内推导边（`logic_edges`）与跨学科/跨专题关联边（`cross_domain_edges`），并附精炼中文数学关系标签（默认灰=同子主题递进、橙 `"2"`=核心定理/运算推导、绿 `"4"`=跨学科基础支撑、紫 `"6"`=跨模块综合应用），强制 `isolated_knowledge_points == 0`。
5. **严格零重叠与手工布局保护**：所有非分组节点两两包围盒零重叠；增量更新时 100% 保留已有节点的 `id/x/y/width/height/color/text` 与手工连线。

## 3. 连线来源与视觉区分

- **域内拓扑边（默认深色）**：自动参考全库已迁入的 `Mathmap/canvas/{二层,三层,四层}/` 提取经核验的直接知识点连边及边标签（优先保留 L3/L4 带标签推导边，去自环与反向重复）。
- **跨章 / 跨册核心依赖边（绿色 `color: "4"`，带中文关系标签）**：由 LLM 审定并记录在 `miaomathmap-fusion-spec.json` 的 `cross_domain_edges` 中，清晰呈现集合→函数、不等式→最值、三角函数→向量/复数/解三角形、集合运算→随机事件概率等跨册知识脉络。

## 4. 验收门禁（`fuse_master_canvas.py --audit-only`）

- JSON 合法，节点 ID 与边 ID 全唯一，零悬空边端点；
- `coverage_ratio == 1.0`（0 漏知识点，0 重复知识点）；
- `broken_links == 0`、`node_overlaps == 0`、`forbidden_embeds_on_master_canvas == 0`；
- 再次运行 `fuse_master_canvas.py --dry-run` 返回 `status: "no_changes"`（跨进程幂等）。
